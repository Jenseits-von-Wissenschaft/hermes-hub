"""Antigravity CLI as a chat's model (``agy -p``, stream-json; agy 1.5.24, facts from agent-routing's adapter).

- One print-mode run per turn; ``--conversation <id>`` continues the chat's conversation, kept in the user's
  Antigravity store (``~/.gemini/antigravity-cli``), which the sign-in (keychain) belongs to: never read or moved.
- Antigravity has no config home and no system prompt flag: Hermes's instructions open the conversation (and come
  again when they change), and the run's settings are a workspace plugin, ``.agents/plugins/hermes-hub/`` in the
  chat's folder (a ``.gitignore`` of ``*`` keeps it out of commits), removed when the turn ends: the guard as its
  PreToolUse hook (JSON answers; a hook that fails blocks the call) and Hermes's tools as its MCP server, which
  Antigravity names ``hermes-hub-chat_hermes`` and calls through ``call_mcp_tool``. The plugin is not named
  ``hermes-hub``: that is the user's own (``hermes hub setup antigravity``), whose server would take the name.
- Nobody can answer Antigravity's own review prompts, so ``--dangerously-skip-permissions`` turns them off; the hook
  still decides every call.
- Models: ``agy models`` (listing only), its slugs carrying the effort (``gemini-4-neon-high``). The PreInvocation hook
  names the model of every request, for the run's evidence.
- Usage: a result counts the whole conversation so far, not this turn (Dec 10: cache reads 956,061, 1,219,856,
  1,763,867, 1,914,859 over four turns of one chat), so the totals of the turn before are kept in the chat's folder
  and taken off.
"""
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from . import LADDER, Launch, Runner, cached, detail, harness_env, ordered, which

STORE = Path.home() / '.gemini' / 'antigravity-cli'
FALLBACK = Path.home() / '.local' / 'bin' / 'agy'
PLUGIN = 'hermes-hub-chat'  # not 'hermes-hub': the user's own plugin of that name would win the server's name
PLUGIN_DIR = Path('.agents') / 'plugins' / PLUGIN
SERVER = f'{PLUGIN}_hermes'
EFFORTS = tuple(level for level in LADDER if level != 'none')  # suffixes known to be efforts; see ``levels``
USAGE = 'antigravity-usage.json'  # each conversation's totals after its last turn
QUIET = ('update_steps',)
DETAIL_KEYS = {'CommandLine': 'command', 'Path': 'path', 'TargetFile': 'path', 'AbsolutePath': 'path',
               'DirectoryPath': 'path', 'Query': 'query', 'Url': 'url', 'Pattern': 'pattern'}
ENV = {'AGY_CLI_DISABLE_AUTO_UPDATE': 'true'}


def split(slug):
    slug = str(slug or '')
    for effort in EFFORTS:
        if slug.endswith('-' + effort):
            return slug[:-len(effort) - 1], effort
    return slug, None


def levels(lines):
    """[(base, effort or None, label)] for ``agy models``'s (slug, name) lines. A suffix this code does not know is
    an effort too when the name shows it in brackets and the same model also comes at a known effort
    ('gemini-4-neon-persistent', "Gemini 4 Neon (Persistent)" beside 'gemini-4-neon-high'); the Orchestrators'
    'gemini-pro-orchestrator-neon' has no such sibling and stays a model of its own."""
    with_known = {split(slug)[0] for slug, _ in lines if split(slug)[1]}
    out = []
    for slug, name in lines:
        base, effort = split(slug)
        head, _, tail = slug.rpartition('-')
        if not effort and head in with_known and re.search(rf'\({re.escape(tail)}\)\s*$', name, re.I):
            base, effort = head, tail
        label = re.sub(rf'\s*\({re.escape(effort)}\)\s*$', '', name, flags=re.I) if effort else name
        out.append((base, effort, label))
    return out


def conversation_exists(conversation):
    return bool(re.fullmatch(r'[0-9A-Za-z-]{1,64}', str(conversation or ''))) and \
        (STORE / 'conversations' / f'{conversation}.db').is_file()


class Stream:
    """Events from ``agy -p --output-format stream-json``: the main conversation's words stream; a subagent's are
    thinking, as are the tools Antigravity runs itself."""

    def __init__(self, run=None):
        self.run = run
        self.roots, self.tools, self.subs = set(), set(), {}
        self.step, self.shown = None, False

    def _turn_usage(self, total):
        """This turn's share of the conversation's running totals. A continued conversation whose totals were never
        kept (a chat from before hermes-hub 0.14) reports nothing this once: Hermes then goes by its own estimate,
        where the running total had it compress, and even reset, a chat that was not long."""
        run = self.run
        conversation = next(iter(self.roots), None) or (run.session if run is not None else None)
        if run is None or run.side or not run.chat_home or not conversation:
            return total
        path = Path(run.chat_home) / USAGE
        try:
            kept = json.loads(path.read_text())
            kept = kept if isinstance(kept, dict) else {}
        except (OSError, ValueError):
            kept = {}
        before = kept.get(conversation)
        kept[conversation] = total
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(kept))
        except OSError:
            pass
        if not run.resume:
            return total
        if not isinstance(before, dict):
            return dict.fromkeys(total, 0)
        # Below the total before, it counts from somewhere new (another Antigravity version): taken as it is.
        fresh = any(total[k] < int(before.get(k) or 0) for k in total)
        return total if fresh else {k: total[k] - int(before.get(k) or 0) for k in total}

    def feed(self, line):
        try:
            event = json.loads(line)
        except ValueError:
            return []
        if not isinstance(event, dict):
            return []
        kind = event.get('event')
        if kind == 'init' and event.get('conversation_id'):
            self.roots.add(event['conversation_id'])
            return [('session', str(event['conversation_id']))]
        if kind == 'result':
            result = event.get('result') if isinstance(event.get('result'), dict) else {}
            usage = result.get('usage') if isinstance(result.get('usage'), dict) else {}
            ok = result.get('status') == 'SUCCESS'
            calls = 1 + sum(1 for conversation, _ in self.tools if not self.roots or conversation in self.roots)
            # This turn's input counts every model call of it, and Hermes reads the prompt size as the chat's: the
            # average call's stands in for the last call's (never more than it; the stream has no per call).
            turn = self._turn_usage({'input': int(usage.get('input_tokens') or 0),
                                     'cached': int(usage.get('cache_read_tokens') or 0),
                                     'output': int(usage.get('output_tokens') or 0)
                                     + int(usage.get('thinking_tokens') or 0)})
            return [('result', {'ok': ok, 'text': str(result.get('response') if ok else (
                result.get('error') or result.get('response') or result.get('status')) or ''), 'usage': {
                'input_tokens': turn['input'] // calls, 'cache_read_input_tokens': turn['cached'] // calls,
                'output_tokens': turn['output']}})]
        step = event.get('step_update') if kind == 'step_update' else None
        if not isinstance(step, dict):
            return []
        conversation, number, state = step.get('conversation_id'), step.get('step_index'), step.get('state')
        main = not self.roots or conversation in self.roots
        out = []
        if step.get('thinking_delta') and main:
            out.append(('thinking', str(step['thinking_delta'])))
        if step.get('step_type') == 'agent_response':
            delta = str(step.get('text_delta') or '')
            if main and delta:
                if self.step != (conversation, number) and self.shown:
                    out.append(('text', '\n\n'))
                self.step, self.shown = (conversation, number), True
                out.append(('text', delta))
            elif delta:
                self.subs[(conversation, number)] = self.subs.get((conversation, number), '') + delta
            if state in ('DONE', 'ERROR') and (conversation, number) in self.subs:
                said = ' '.join(self.subs.pop((conversation, number)).split())
                if said:
                    out.append(('thinking', f'↳ {said[:600]}\n'))
        elif step.get('step_type') == 'tool' and (conversation, number) not in self.tools:
            self.tools.add((conversation, number))
            info = step.get('tool_info') if isinstance(step.get('tool_info'), dict) else {}
            name = str(step.get('tool_name') or info.get('name') or '')
            params = info.get('parameters') if isinstance(info.get('parameters'), dict) else {}
            server = next((v for k, v in params.items() if 'server' in k.lower()), None)
            if name not in QUIET and not (name == 'call_mcp_tool' and server == SERVER):
                shown = detail({DETAIL_KEYS.get(k, k): v for k, v in params.items()})
                out.append(('thinking', f"{'' if main else '↳ '}→ {name}{shown}\n"))
        return out

    def end(self, code):
        return None


class Antigravity(Runner):
    harness, title, binary = 'antigravity', 'Antigravity', 'agy'
    tool_hint = (f"Hermes's tools are on the MCP server `{SERVER}`: call them with call_mcp_tool "
                 f"(ServerName {SERVER}).")

    def locate(self):
        return which('agy', FALLBACK)

    def _listing(self):
        def compute():
            binary = self.locate()
            if not binary:
                return None
            try:
                text = subprocess.run([binary, 'models'], capture_output=True, text=True, timeout=60,
                                      env=harness_env(ENV)).stdout
            except (OSError, subprocess.SubprocessError):
                return None
            lines = []
            for line in text.splitlines():
                slug, _, name = line.partition('\t')
                if name.strip() and slug.strip():
                    lines.append((slug.strip(), name.strip()))
            found = {}
            for base, effort, label in levels(lines):
                entry = found.setdefault(base, {'model': base, 'label': label, 'efforts': []})
                if effort:
                    entry['efforts'].append(effort)
            return [dict(e, efforts=ordered(e['efforts'])) for e in found.values()]
        return cached('agy-models', 600, compute) or []

    def models(self):
        return [dict(item, default_effort=None) for item in self._listing()]

    def find(self, name):
        wanted = re.sub(r'[\s_-]+', '-', name.strip().lower())
        for item in self._listing():
            if wanted in (item['model'].lower(), re.sub(r'[\s_-]+', '-', item['label'].lower())):
                return dict(item, default_effort=None)
        return None

    def parser(self, run=None):
        return Stream(run)

    def has_session(self, record):
        return conversation_exists(record.get('session'))

    def adopt(self, session, folder, last_run, chat_home):
        return conversation_exists(session)

    def _plugin(self, run):
        folder = Path(run.folder) / PLUGIN_DIR
        created = [str(p) for p in (folder.parent.parent, folder.parent, folder) if not p.exists()]
        folder.mkdir(parents=True, exist_ok=True)
        command = ' '.join(shlex.quote(str(part)) for part in run.hook)
        files = {'plugin.json': json.dumps({'name': PLUGIN, 'version': '1.0.0',
                                            'description': "hermes-hub: this Hermes chat's guard and tools"}),
                 'hooks.json': json.dumps({PLUGIN: {
                     'PreToolUse': [{'matcher': '*', 'hooks': [{'command': command,
                                                                'timeout': int(run.hook_seconds)}]}],
                     'PreInvocation': [{'command': command, 'timeout': 30}]}}, indent=2),
                 '.gitignore': '*\n'}
        if run.mcp:
            from ..harness_kit import places
            files['mcp_config.json'] = json.dumps({'mcpServers': {'hermes': places.antigravity_server(run.mcp)}},
                                                  indent=2)
        for name, text in files.items():
            (folder / name).write_text(text)
        (Path(run.run_dir) / 'agy-plugin.json').write_text(json.dumps({'folder': str(folder), 'created': created}))

    def launch(self, run):
        binary = self.binary_of(run)
        env = harness_env(dict(run.env, **ENV))
        text = run.text
        if run.side and run.system:
            text = f'{run.system}\n\n{text}'
        argv = [binary, '-p', text, '--output-format', 'stream-json', '--model', run.model,
                '--dangerously-skip-permissions', '--disable-slash-commands',
                '--log-file', str(Path(run.run_dir) / 'agy.log')]
        if run.effort:
            argv += ['--effort', run.effort]
        if not run.side:
            self._plugin(run)
            if run.resume:
                argv += ['--conversation', run.session]
        return Launch(argv, env, run.folder)

    def after(self, run):
        if run is None:
            return
        if run.side:
            if run.session:
                self.forget({'session': run.session, 'folder': run.folder})
            return
        try:
            record = json.loads((Path(run.run_dir) / 'agy-plugin.json').read_text())
        except (OSError, ValueError):
            return
        shutil.rmtree(record['folder'], ignore_errors=True)
        for path in reversed(record.get('created') or []):
            try:
                Path(path).rmdir()  # only folders the run made, and only when nothing else is in them
            except OSError:
                pass

    def forget(self, record):
        conversation = (record or {}).get('session')
        if not re.fullmatch(r'[0-9A-Za-z-]{1,64}', str(conversation or '')):
            return
        binary = self.locate()
        if binary:
            folder = (record or {}).get('folder')
            try:
                subprocess.run([binary, 'conversations', 'clean', '--yes', str(conversation)],
                               cwd=folder if folder and Path(folder).is_dir() else None, capture_output=True,
                               timeout=60, env=harness_env(ENV))
            except (OSError, subprocess.SubprocessError):
                pass
        # `conversations clean` leaves the conversation's transcript logs in brain/<id> (agent-routing 1.25.1).
        shutil.rmtree(STORE / 'brain' / str(conversation), ignore_errors=True)


RUNNER = Antigravity()
