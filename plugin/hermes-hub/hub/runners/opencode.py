"""OpenCode as a chat's model (``opencode run --format json --standalone``; probed on 2.0.32, Dec 8).

- One run per turn with stdin closed; ``-s ses_…`` creates the chat's session on first use and continues it after
  (the hub picks the id). Sessions stay in the user's OpenCode store; ``session delete`` removes one.
- The user's own OpenCode setup loads (their providers, sign-ins, models); the run adds, through
  ``OPENCODE_CONFIG_CONTENT`` (which needs ``--standalone``), Hermes's tools as the MCP server ``hermes_chat`` and a
  plugin of the run's: Hermes's system prompt into every model request (OpenCode's ``context`` hook) and the guard
  before every tool call (``execute.before``; a thrown error refuses the call). ``--auto`` answers OpenCode's own
  permission prompts, which nobody can answer in a run: the guard decides.
- Text and reasoning come whole, as each part ends; there is no final event (a clean exit is the end), and the last
  step's tokens are not in the stream.
- Models: OpenCode lists hundreds (its OpenRouter catalogue among them), so the menu lists only the user's own
  choices in OpenCode, its favourites and recent models, and the default model of their config, plus the hub's
  ``models_opencode`` setting. Any other model OpenCode has can be typed: "Opus 5.5 in OpenCode", or
  "anthropic/claude-opus-5-5 in OpenCode" (``find``). Its variants are the efforts (``-m provider/model#variant``).
"""
import json
import os
import re
import secrets
import subprocess
from pathlib import Path

from . import Launch, Runner, cached, detail, harness_env, ordered, pretty, read_json, which

FALLBACK = Path.home() / '.opencode' / 'bin' / 'opencode'
STATE = Path.home() / '.local' / 'state' / 'opencode' / 'model.json'
SERVER = 'hermes_chat'
# Never offered or matched: ChatGPT and Claude models through OpenRouter (the user's own sign-ins serve them), the
# Alibaba Coding Plan, and Kimi's smaller window.
REFUSED = (re.compile(r'^openrouter/~?(openai|anthropic)/'), re.compile(r'alibaba|coding-plan|dashscope', re.I),
           re.compile(r'k3-256k', re.I))
MAKERS = {'claude': 'anthropic', 'gpt': 'openai', 'o3': 'openai', 'o4': 'openai', 'gemini': 'google',
          'deepseek': 'deepseek', 'kimi': 'moonshotai', 'grok': 'xai', 'qwen': 'alibaba'}
PLUGIN = r'''import { spawnSync } from "node:child_process"
import fs from "node:fs"

// hermes-hub: this Hermes chat's system prompt and guard, for one OpenCode run (written by hermes-hub).
export default {
  id: "hermes-hub-chat",
  async setup(ctx) {
    const o = ctx.options || {}
    if (o.system_file) {
      ctx.session.hook("context", (event) => {
        try {
          const text = fs.readFileSync(o.system_file, "utf8")
          if (text) event.system.push({ type: "text", text })
        } catch {}
      })
    }
    if (Array.isArray(o.guard) && o.guard.length) {
      ctx.tool.hook("execute.before", (call) => {
        const payload = JSON.stringify({ tool_name: call.tool, tool_input: call.input || {},
                                         cwd: (ctx.location && ctx.location.directory) || "" })
        const run = spawnSync(o.guard[0], o.guard.slice(1), { input: payload, encoding: "utf8",
                                                               timeout: (o.timeout || 960) * 1000 })
        if (run.status !== 0) throw new Error(String(run.stderr || "").trim() || "hermes-hub refused this call")
      })
    }
  },
}
'''


def refused(model_id):
    return any(pattern.search(model_id) for pattern in REFUSED)


class Stream:
    def __init__(self):
        self.shown, self.error, self.usage = False, None, {}

    def feed(self, line):
        try:
            event = json.loads(line)
        except ValueError:
            return []
        if not isinstance(event, dict):
            return []
        kind = event.get('type')
        part = event.get('part') if isinstance(event.get('part'), dict) else {}
        if kind == 'text' and part.get('text'):
            piece = ('\n\n' if self.shown else '') + str(part['text'])
            self.shown = True
            return [('text', piece)]
        if kind == 'reasoning' and str(part.get('text') or '').strip():
            return [('thinking', str(part['text']).strip() + '\n')]
        if kind == 'tool_use':
            tool = str(part.get('tool') or '')
            state = part.get('state') if isinstance(part.get('state'), dict) else {}
            if tool == 'execute' or tool.startswith(SERVER + '_'):
                return []  # Hermes's tools: they show as this model's tool calls
            line_ = f'→ {tool}{detail(state.get("input"))}\n'
            if state.get('status') == 'error':
                line_ += f"  ✗ {' '.join(str(state.get('error') or '').split())[:200]}\n"
            return [('thinking', line_)]
        if kind == 'step_finish':
            tokens = part.get('tokens') if isinstance(part.get('tokens'), dict) else {}
            cache = tokens.get('cache') if isinstance(tokens.get('cache'), dict) else {}
            self.usage = {'input_tokens': int(tokens.get('input') or 0),
                          'cache_read_input_tokens': int(cache.get('read') or 0),
                          'cache_creation_input_tokens': int(cache.get('write') or 0),
                          'output_tokens': self.usage.get('output_tokens', 0) + int(tokens.get('output') or 0)
                          + int(tokens.get('reasoning') or 0)}
            return []
        if kind == 'error':
            error = event.get('error') if isinstance(event.get('error'), dict) else {}
            self.error = str(error.get('message') or error.get('type') or 'error')
            return [('result', {'ok': False, 'text': self.error, 'usage': dict(self.usage)})]
        return []

    def end(self, code):
        if self.error:
            return None
        return {'ok': code == 0, 'text': '' if code == 0 else f'OpenCode exited with code {code}',
                'usage': dict(self.usage)}


class OpenCode(Runner):
    harness, title, binary = 'opencode', 'OpenCode', 'opencode'
    result_on_exit = True
    takes_settings = True
    tool_hint = (f"Hermes's tools are on your MCP server `{SERVER}` (call them as {SERVER}_<name>, through "
                 'execute where OpenCode asks for it).')

    def locate(self):
        return which('opencode', FALLBACK)

    def catalogue(self):
        """[{'id', 'provider', 'name', 'variants'}] of every model OpenCode has (listing only, no model call). Only
        these fields are kept: OpenCode's listing can carry provider settings."""
        def compute():
            binary = self.locate()
            if not binary:
                return None
            try:
                out = subprocess.run([binary, 'api', '--standalone', 'model.list'], capture_output=True, text=True,
                                     timeout=90, stdin=subprocess.DEVNULL, env=harness_env()).stdout
                data = json.loads(out)
            except (OSError, subprocess.SubprocessError, ValueError):
                return None
            rows = data.get('data') if isinstance(data, dict) else data
            found = []
            for item in rows or []:
                if not isinstance(item, dict) or not item.get('id') or not item.get('providerID'):
                    continue
                variants = [v.get('id') for v in item.get('variants') or [] if isinstance(v, dict) and v.get('id')]
                found.append({'id': str(item['id']), 'provider': str(item['providerID']),
                              'name': str(item.get('name') or ''), 'variants': ordered(variants)})
            return found
        return cached('opencode-models', 1800, compute) or []

    def _item(self, row):
        full = f"{row['provider']}/{row['id']}"
        efforts = [v for v in row['variants'] if v != 'none'] or row['variants']
        return {'model': full, 'label': pretty(row['id'].rpartition('/')[2]), 'efforts': efforts,
                'default_effort': None}

    def chosen(self, setting=None):
        """The models the user picked in OpenCode (favourites, recent, the config's model) and in the hub."""
        picks = []
        state = read_json(STATE, {}) or {}
        for key in ('favorite', 'recent'):
            for entry in state.get(key) or []:
                if isinstance(entry, dict) and entry.get('providerID') and entry.get('modelID'):
                    picks.append(f"{entry['providerID']}/{entry['modelID']}")
        config_dir = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'opencode'
        for name in ('opencode.json', 'config.json'):
            config = read_json(config_dir / name, {}) or {}
            if isinstance(config.get('model'), str):
                picks.append(config['model'])
        extra = setting('models_opencode') if callable(setting) else None
        picks += [str(p).strip() for p in (extra or []) if str(p).strip()]
        return [p for p in dict.fromkeys(picks) if '/' in p and not refused(p)]

    def models(self, setting=None):
        rows = {f"{r['provider']}/{r['id']}": r for r in self.catalogue()}
        items, labels = [], {}
        for full in self.chosen(setting):
            row = rows.get(full) or {'provider': full.split('/', 1)[0], 'id': full.split('/', 1)[1], 'variants': []}
            item = self._item(row)
            labels.setdefault(item['label'], []).append(item)
            items.append(item)
        for same in labels.values():
            if len(same) > 1:  # the same model from two providers: say which
                for item in same:
                    item['label'] += f" ({item['model'].split('/', 1)[0]})"
        return items

    def find(self, name, with_refused=False):
        """A model OpenCode has, by its id ('anthropic/claude-opus-5-5', 'claude-opus-5-5') or its name ('Opus 5.5'):
        the maker's own provider first, OpenRouter last."""
        wanted = re.sub(r'[\s_-]+', '-', name.strip().lower())
        hits = []
        for row in self.catalogue():
            full = f"{row['provider']}/{row['id']}"
            if refused(full) and not with_refused:
                continue
            keys = {full.lower(), row['id'].lower(), re.sub(r'[\s_-]+', '-', pretty(row['id'].rpartition('/')[2])
                                                             .lower()), re.sub(r'[\s_-]+', '-', row['name'].lower())}
            if wanted in keys:
                hits.append(row)
        if not hits:
            return None

        def rank(row):
            maker = next((p for prefix, p in MAKERS.items() if row['id'].rpartition('/')[2].startswith(prefix)), None)
            return (row['provider'] != maker, row['provider'] == 'openrouter', row['provider'])
        return self._item(sorted(hits, key=rank)[0])

    def refusal(self, name):
        """Why a model OpenCode has is not offered, or None."""
        if self.find(name, with_refused=True) and not self.find(name):
            return (f'OpenCode has {name} only through OpenRouter or a plan you keep off (ChatGPT and Claude models '
                    'never go through OpenRouter; no Alibaba Coding Plan), so the hub does not run it there.')
        return None

    def step_refusal(self):
        return ('OpenCode does not tell the hub which model answered, so a routed step on it cannot be checked; '
                'it stays a model for your chats')

    def new_session(self):
        return 'ses_hub' + secrets.token_hex(10)

    def parser(self, run=None):
        return Stream()

    def has_session(self, record):
        return bool(re.fullmatch(r'ses[0-9A-Za-z_]{4,64}', str(record.get('session') or '')))

    def launch(self, run):
        binary = self.binary_of(run)
        run_dir = Path(run.run_dir)
        model = run.model + (f'#{run.effort}' if run.effort else '')
        config = {}
        if not run.side:
            plugin = run_dir / 'opencode-plugin'
            plugin.mkdir(exist_ok=True)
            (plugin / 'index.js').write_text(PLUGIN)
            (run_dir / 'system.txt').write_text(run.system or '')
            config['plugins'] = [{'package': str(plugin), 'options': {
                'system_file': str(run_dir / 'system.txt'), 'guard': [str(p) for p in run.hook or []],
                'timeout': int(run.hook_seconds)}}]
            if run.mcp:
                config['mcp'] = {'servers': {SERVER: {'type': 'local', 'command': [str(p) for p in run.mcp]}}}
        env = harness_env(dict(run.env, OPENCODE_CONFIG_CONTENT=json.dumps(config)))
        if run.side:
            run.session = 'ses_hubside' + secrets.token_hex(8)
        text = f'{run.system}\n\n{run.text}' if run.side and run.system else run.text
        argv = [binary, 'run', '--format', 'json', '--standalone', '--auto', '--thinking', '-m', model,
                '-s', run.session, text]
        return Launch(argv, env, run.folder)

    def after(self, run):
        if run is not None and run.side and run.session:
            self.forget({'session': run.session, 'folder': run.folder})

    def forget(self, record):
        session = (record or {}).get('session')
        binary = self.locate()
        if not binary or not re.fullmatch(r'ses[0-9A-Za-z_]{4,64}', str(session or '')):
            return
        folder = (record or {}).get('folder')
        try:
            subprocess.run([binary, 'session', 'delete', '--standalone', str(session)], capture_output=True,
                           timeout=60, stdin=subprocess.DEVNULL, env=harness_env(),
                           cwd=folder if folder and Path(folder).is_dir() else None)
        except (OSError, subprocess.SubprocessError):
            pass


RUNNER = OpenCode()
