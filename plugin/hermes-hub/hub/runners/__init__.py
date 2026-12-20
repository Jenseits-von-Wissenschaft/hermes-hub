"""The coding harnesses a Hermes chat can run as its model (HB7): one runner per harness.

A runner knows its harness: the models it offers, how to start one turn (and a side job), what its stream says, and
how its sessions are continued and removed. The engine (``hub/models.py``) does the rest: the chat, Hermes's tools,
the guard and its approvals, the record of sessions.

Events a runner's parser gives: ``('session', id)``, ``('text', piece)``, ``('thinking', piece)``, ``('model', id)``
(the model that answered, where the stream names it) and
``('result', {'ok', 'text', 'usage'})``, with usage in Claude's names (``input_tokens``, ``cache_read_input_tokens``,
``cache_creation_input_tokens``, ``output_tokens``), which the provider turns into Hermes's.
"""
import importlib
import json
import os
import re
import shutil
import time
from pathlib import Path

# The levels this code knows, lowest first: only for putting a harness's own list in order. A harness's level that
# is not here (Codex's 'persistent', Dec 14) is kept all the same (``ordered``).
LADDER = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')
# The only variables a harness inherits. Provider keys from Hermes's .env stay out: they would switch the harness off
# the user's own sign-in (agent-routing's PASS_ENV).
PASS_ENV = ('HOME', 'USER', 'LOGNAME', 'PATH', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TMPDIR', 'TERM', 'TZ',
            'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME',
            'KIMI_CODE_HOME', 'DSH_HOME')
EXTRA_PATH = (Path.home() / '.local' / 'bin', Path('/opt/homebrew/bin'), Path('/usr/local/bin'))
WORDS = {'gpt': 'GPT', 'deepseek': 'DeepSeek', 'glm': 'GLM', 'k3': 'K3', 'k3.1': 'K3.1'}
# Hermes tools every harness has its own of: never served to it.
NATIVE = frozenset({'terminal', 'process', 'read_file', 'write_file', 'patch', 'search_files', 'execute_code',
                    'delegate_task', 'web_search', 'web_extract'})
# Kimi Code is set aside (the user, Dec 5: its sign-in has no subscription access); agent-routing keeps its adapter.
MODULES = {'claude-code': 'claude', 'codex-cli': 'codex', 'antigravity': 'antigravity',
           'deepseek-harness': 'dsh', 'opencode': 'opencode'}
SESSION_ID = re.compile(r'[0-9A-Za-z_.:-]{1,128}')


def pretty(model):
    """'claude-opus-5-5' -> 'Opus 5.5'; 'gpt-6.1-sol' -> 'GPT 6.1 Sol'."""
    words = str(model).removeprefix('claude-').replace('-', ' ').split()
    if len(words) > 2 and len(words[-1]) == 8 and words[-1].isdigit():  # a dated id: 'claude-opus-4-5-20251101'
        words = words[:-1]
    if len(words) > 2 and words[-1].isdigit() and words[-2].isdigit():
        words = words[:-2] + [f'{words[-2]}.{words[-1]}']
    return ' '.join(WORDS.get(w, w.capitalize() if w.isalpha() else w[:1].upper() + w[1:]) for w in words) or model


def ordered(levels):
    """A harness's own levels, lowest first, every one it names. When its list is already in order (Codex's, Claude
    Code's), a level the ladder does not know stays where the harness put it; otherwise the known ones are put in
    order and the others come after them, as new levels so far have come at the top."""
    seen = list(dict.fromkeys(str(level).strip().lower() for level in levels or [] if level and str(level).strip()))
    known = [level for level in seen if level in LADDER]
    in_order = sorted(known, key=LADDER.index)
    return seen if known == in_order else in_order + [level for level in seen if level not in LADDER]


def detail(args):
    """A short line for a tool call the harness runs itself."""
    args = args if isinstance(args, dict) else {}
    for key in ('command', 'cmd', 'file_path', 'path', 'filePath', 'pattern', 'url', 'query', 'description', 'prompt',
                'CommandLine', 'TargetFile', 'AbsolutePath', 'Query', 'Url'):
        value = args.get(key)
        if value:
            value = ' '.join(value) if isinstance(value, list) else str(value)
            return ': ' + ' '.join(value.split())[:140]
    return ''


def search_path():
    return os.pathsep.join([os.environ.get('PATH', '')] + [str(p) for p in EXTRA_PATH])


def which(binary, *fallbacks):
    found = shutil.which(binary) or shutil.which(binary, path=search_path())
    if found:
        return found
    for path in fallbacks:
        if Path(path).is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


PROXY_NAMES = ('https_proxy', 'http_proxy', 'all_proxy')
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


def proxy_env():
    """The proxy the user's own apps go through, for the harness. The gateway runs under launchd without proxy
    variables; Hermes's own Python reads the system's proxy settings, but Codex CLI and Claude Code read only the
    variables, so they connected directly. Dec 21, on a network where chatgpt.com resolves to a Facebook address,
    Codex CLI got Facebook's certificate and gave up. Proxy variables Hermes has are passed as they are; without
    any, the system's proxy (System Settings → Network, or what an app such as Clash Verge set there) is used."""
    given = {name: value for name, value in os.environ.items()
             if name.lower() in PROXY_NAMES + ('no_proxy',) and value}
    if any(name.lower() in PROXY_NAMES for name in given):
        return given
    try:  # macOS's own reader: urllib's getproxies() stops at a lone NO_PROXY variable
        import urllib.request
        system = (getattr(urllib.request, 'getproxies_macosx_sysconf', None) or urllib.request.getproxies)()
    except Exception:  # no system settings to read: the harness connects as it would anyway
        return given
    env = dict(given)
    for scheme in ('https', 'http'):
        url = str(system.get(scheme) or '')
        if url.startswith(('http://', 'https://', 'socks')):
            env[f'{scheme.upper()}_PROXY'] = env[f'{scheme}_proxy'] = url
    if len(env) == len(given):
        return given
    skip = [h.strip() for h in str(given.get('NO_PROXY') or given.get('no_proxy') or system.get('no') or '').split(',')]
    skip = ','.join(dict.fromkeys([h for h in skip if h] + list(LOCAL_HOSTS)))
    env['NO_PROXY'] = env['no_proxy'] = skip
    return env


def harness_env(extra=None):
    env = {name: os.environ[name] for name in PASS_ENV if name in os.environ}
    env.update(proxy_env())
    env['PATH'] = search_path()
    env.update(extra or {})
    return env


def sane(session):
    return bool(session) and bool(SESSION_ID.fullmatch(str(session)))


class Run:
    """What the engine gives a runner for one turn (or a side job):

    home, run_dir, chat_home (this chat's folder for the harness's own state), folder (where it works), folders (where
    it may write), model, effort, session (to continue, or the id to start, or None), resume (bool), text (the
    message: for a harness without a system prompt per call, Hermes's instructions come first in a new session),
    blocks (Claude content blocks), system (Hermes's system prompt with the hub's lines), mcp (the proxy's command
    line, or None), hook (the guard's command line, or None), hook_seconds, env, side (a side job: no tools, no
    session), modes (the guard's modes), step (a routed step's ``guard.step_rules``, or None: an ordinary chat)."""

    def __init__(self, **fields):
        self.home = self.run_dir = self.chat_home = self.folder = None
        self.folders, self.model, self.effort, self.session, self.resume = [], None, None, None, False
        self.text, self.blocks, self.system, self.mcp, self.hook = '', None, '', None, None
        self.hook_seconds, self.env, self.side, self.modes, self.binary, self.step = 960, {}, False, {}, None, None
        self.__dict__.update(fields)


class Launch:
    def __init__(self, argv, env=None, cwd=None, stdin=None, keep_stdin=False):
        self.argv, self.env, self.cwd, self.stdin, self.keep_stdin = list(argv), env or {}, cwd, stdin, keep_stdin


class Runner:
    harness = title = binary = ''
    system_each_turn = False  # Hermes's system prompt goes with every call (else in a new session's first message)
    result_on_exit = False  # the stream may end without a result: the parser's ``end(code)`` gives it
    images = False  # takes the user's images
    takes_settings = False  # models(setting) reads the hub's settings
    native = NATIVE
    tool_hint = "Hermes's tools are on your MCP server `hermes`."
    shell_always = False  # reads files through its shell, so a routed step keeps the shell (guard.step_rules)

    def locate(self):
        return which(self.binary)

    def binary_of(self, run):
        found = run.binary or self.locate()
        if not found:
            raise ValueError(f'{self.title} (`{self.binary}`) is not installed or not on PATH')
        return found

    def adopt(self, session, folder, last_run, chat_home):
        """A Routing orchestrator session of this harness (its folder, its last run folder): bring what the session
        needs into ``chat_home`` and say whether it can go on."""
        return False

    def ready(self):
        return bool(self.locate())

    def step_refusal(self):
        """Why this harness cannot run a routed step (agent-routing), or None. A step needs the guard before every
        tool call, and evidence of the model that answered."""
        return None

    def used(self, run):
        """The model requests the harness's own records of this run name: [(model, effort or None)], beside those the
        guard's hook and the parser saw."""
        return []

    def models(self):
        """[{'model', 'label', 'efforts', 'default_effort'}] the harness offers (listing only, no model call)."""
        return []

    def find(self, name):
        """A model the user typed that the menu does not list, or None."""
        return None

    def refusal(self, name):
        """Why the harness has this model but the hub does not run it, or None."""
        return None

    def default_effort(self, efforts):
        efforts = list(efforts or [])
        return 'high' if 'high' in efforts else (efforts[-1] if efforts else None)

    def new_session(self):
        return None

    def launch(self, run):
        raise NotImplementedError

    def parser(self, run=None):
        raise NotImplementedError

    def has_session(self, record):
        return bool(record and sane(record.get('session')))

    def forget(self, record):
        """The chat is gone (deleted, or 30 days without a turn): the session's files leave the harness's store."""

    def after(self, run):
        """The turn ended: undo what the launch put in the chat's folder."""


_RUNNERS = {}


def runner(harness):
    if harness not in MODULES:
        return None
    if harness not in _RUNNERS:
        module = importlib.import_module(f'{__name__}.{MODULES[harness]}')
        _RUNNERS[harness] = module.RUNNER
    return _RUNNERS[harness]


def runners():
    return [runner(harness) for harness in MODULES]


_CACHE = {}


def cached(key, seconds, compute):
    """A listing kept a while (some harnesses ask their servers for it)."""
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < seconds:
        return hit[1]
    value = compute()
    if value:
        _CACHE[key] = (time.time(), value)
    return value


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default
