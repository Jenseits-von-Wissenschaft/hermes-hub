"""``hermes hub setup <harness>`` and its undo: the Hermes priors hooks in the user's own harness config, with backups.

| Harness | What setup writes | When it starts working |
| --- | --- | --- |
| Codex CLI | hook groups in ``$CODEX_HOME/hooks.json`` (``~/.codex``) | after the user trusts the hooks once in Codex (``/hooks``): Codex runs no new or changed hook before that |
| Claude Code | the plugin ``hermes-hub`` from a local marketplace in the hub's data folder, installed at user scope with Claude Code's own ``claude plugin`` commands (Claude Code keeps its own copy in ``plugins/cache``), so ``settings.json`` gets only Claude Code's own records | the next session |
| Antigravity | the plugin ``hermes-hub``, installed with ``agy plugin install`` into ``~/.gemini/config/plugins`` | the next conversation, in the CLI and in the Antigravity app, which shares that folder |

The hooks run ``bin/hermes-priors`` (``priors_cli.py``), in one of two modes (``--mode``, kept in ``setup.json``):

- **ask** (the default from 0.2.0): a prompt hook (Codex CLI and Claude Code ``UserPromptSubmit``, Antigravity
  ``PreInvocation``) that gives the priors only once the user asks for the hub ("use my Hermes hub"), plus, for
  Codex CLI and Claude Code, a ``compact`` session-start hook that gives them again to the sessions the user turned
  the hub on in;
- **always**: a session-start hook on new, cleared and compacted sessions, never on resumed ones.

Backups: before its first change to a harness, setup copies every file it or the harness's own commands may change
to ``<home>/backups/hermes-hub-<harness>-<time>/`` with a manifest, and ``setup.json`` in the hub's data folder
records it. Undo takes back what setup added: the harness's own uninstall command first, then file by file:

- a file setup created is removed once it holds nothing else;
- a file that matches its backup again once the hub's entries are gone (or that has not changed since setup) is
  restored from the backup byte for byte;
- a file changed since setup by someone else keeps those changes, without the hub's entries, and its backup stays.

Setup run again refreshes the hub's entries and keeps the first backup, so undo still returns to the state before
the hub.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from . import NAME, VERSION

PLUGIN_DIR = Path(__file__).resolve().parents[1]
DATA = Path('plugin-data') / NAME
MARK = f'/{NAME}/bin/hermes-priors'  # how the hub's own hook entries are recognized
HOOK_SECONDS = 15
SESSION_MATCHER = 'startup|clear|compact'  # resumed sessions have the priors in their transcript
ASK_MATCHER = 'compact'  # ask mode: the sessions the hub is on in get the priors again after a compaction
MODES = ('ask', 'always')
DEFAULT_MODE = 'ask'
CODEX_CONTEXT_TOKENS = 4000  # Codex's default additionalContextLimit is 2,500 tokens; the priors are about 2,000
CLAUDE_ID = f'{NAME}@{NAME}'  # plugin@marketplace
SERVER = 'hermes'  # the MCP server's name in each harness (HB3)
TOOLS_SECONDS = 900
TOML_BEGIN = f'# {NAME} begin: the hub\'s `hermes` MCP server (hermes hub undo codex removes this block)'
TOML_END = f'# {NAME} end'
TOML_BLOCK = re.compile(r'\n?' + re.escape(TOML_BEGIN) + r'.*?' + re.escape(TOML_END) + r'\n?', re.S)
HARNESSES = ('codex-cli', 'claude-code', 'antigravity')
LABELS = {'codex-cli': 'Codex CLI', 'claude-code': 'Claude Code', 'antigravity': 'Antigravity'}
ALIASES = {'codex': 'codex-cli', 'claude': 'claude-code', 'agy': 'antigravity'}
BINARIES = {'codex-cli': 'codex', 'claude-code': 'claude', 'antigravity': 'agy'}
DESCRIPTION = "Hermes hub: the user's working style and Hermes memory in their own sessions (read only)."
WHEN = {'ask': 'when you ask for it in a prompt ("use my Hermes hub")',
        'always': 'at the start of every new, cleared or compacted session'}


class SetupError(Exception):
    pass


def mode_of(mode):
    mode = str(mode or DEFAULT_MODE).lower()
    if mode not in MODES:
        raise SetupError(f"unknown mode {mode!r}: use {' or '.join(MODES)}")
    return mode


def canonical(name):
    name = ALIASES.get(str(name or '').lower(), str(name or '').lower())
    if name not in HARNESSES:
        raise SetupError(f"unknown harness {name!r}: use {', '.join(HARNESSES)}")
    return name


class Places:
    """Where each harness keeps its config, read from the environment: tests point it at scratch folders."""

    def __init__(self, home, environ=None, plugin_dir=None):
        self.environ = dict(os.environ if environ is None else environ)
        self.home = Path(home).expanduser()
        self.plugin_dir = Path(plugin_dir or PLUGIN_DIR)
        user = Path(self.environ.get('HOME') or Path.home())
        self.user = user
        self.codex = Path(self.environ.get('CODEX_HOME') or user / '.codex')
        self.claude = Path(self.environ.get('CLAUDE_CONFIG_DIR') or user / '.claude')
        self.gemini = user / '.gemini' / 'config'
        self.data = self.home / DATA

    def binary(self, harness):
        name = BINARIES[harness]
        found = shutil.which(name, path=self.environ.get('PATH'))
        if found:
            return found
        fallback = self.user / '.local' / 'bin' / name  # the installers' place; a GUI's PATH may lack it
        return str(fallback) if fallback.is_file() and os.access(fallback, os.X_OK) else None

    def spec(self, harness):
        """The spec file the harness's ``hermes`` MCP server reads, written by the hub's server in the gateway."""
        return self.data / 'serve' / harness / 'hermes-tools.json'

    def tools_server(self, harness):
        """The ``hermes`` MCP server entry: the hub's launcher of the kit's proxy, with the harness's spec."""
        return {'command': str(self.plugin_dir / 'bin' / 'hermes-tools'), 'args': [str(self.spec(harness))]}

    def hook_command(self, harness, mode='always', event='session'):
        """The hook's command line. Antigravity's runs through ``sh -c`` and must print JSON whatever happens, so
        its command prints ``{}`` should the hub's script be gone (removed without ``undo``)."""
        launcher = str(self.plugin_dir / 'bin' / 'hermes-priors')
        parts = [launcher, '--harness', harness]
        if mode == 'ask':
            parts += ['--mode', 'ask']
        if event == 'prompt':
            parts += ['--event', 'prompt']
        if self.home.resolve() != (self.user / '.hermes').resolve():
            parts += ['--home', str(self.home)]
        command = ' '.join(shlex.quote(part) for part in parts)
        if harness == 'antigravity':
            return f"test -x {shlex.quote(launcher)} && {command} || printf '{{}}'"
        return command


# --- files, backups and state ------------------------------------------------------------------------------------

def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _file_digest(path):
    try:
        return _digest(Path(path).read_bytes())
    except OSError:
        return None


def _read_json(path, default):
    path = Path(path)
    if not path.exists():
        return default
    try:
        value = json.loads(path.read_text())
    except ValueError as exc:
        raise SetupError(f'{path} is not valid JSON ({exc}); fix it or move it away first') from None
    return value


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + '\n')


def _prune(value):
    """The value without empty containers and nulls, for comparing a file with its backup."""
    if isinstance(value, dict):
        pruned = {k: _prune(v) for k, v in value.items()}
        return {k: v for k, v in pruned.items() if v not in (None, {}, [])}
    if isinstance(value, list):
        return [_prune(v) for v in value]
    return value


def state_path(home):
    return Path(home) / DATA / 'setup.json'


def load_state(home):
    try:
        value = json.loads(state_path(home).read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _save_state(home, state):
    _write_json(state_path(home), state)


def _backup(places, harness, paths):
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    folder = places.home / 'backups' / f'{NAME}-{harness}-{stamp}'
    number = 1
    while folder.exists():  # never another backup's folder, even within the same second
        number += 1
        folder = places.home / 'backups' / f'{NAME}-{harness}-{stamp}-{number}'
    files = {}
    for index, path in enumerate(paths):
        path = Path(path)
        entry = {'existed': path.is_file()}
        if path.is_file():
            name = f'{index}-{path.name}'
            (folder / 'files').mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, folder / 'files' / name)
            entry.update(backup=name, sha256=_file_digest(path))
        files[str(path)] = entry
    folder.mkdir(parents=True, exist_ok=True)
    _write_json(folder / 'manifest.json', {'harness': harness, 'created': stamp, 'hub': VERSION, 'files': files})
    return str(folder), files


def _settle(path, entry, folder, clean):
    """Put one file back after the harness's own uninstall. ``clean(data)`` drops the hub's entries from its JSON."""
    path, folder = Path(path), Path(folder)
    saved = folder / 'files' / entry['backup'] if entry.get('backup') else None
    if not path.exists():
        if entry['existed'] and saved is not None and saved.is_file():
            shutil.copy2(saved, path)
            return f'{path}: restored from the backup'
        return f'{path}: absent, as before'
    current = path.read_bytes()
    if entry.get('after') and _digest(current) == entry['after'] and not entry['existed']:
        path.unlink()
        return f'{path}: removed (setup created it)'
    try:
        cleaned = clean(json.loads(current))
    except ValueError:
        return f'{path}: not valid JSON now, left alone (backup: {saved or "none, setup created it"})'
    if entry['existed'] and saved is not None and saved.is_file():
        try:
            before = _prune(clean(json.loads(saved.read_text())))
        except ValueError:
            before = None
        if _prune(cleaned) == before or (entry.get('after') and _digest(current) == entry['after']):
            shutil.copy2(saved, path)
            return f'{path}: restored from the backup'
        _write_json(path, cleaned)
        return f"{path}: changed since setup, so your changes stay and only the hub's entries were removed " \
               f'(backup: {saved})'
    if not _prune(cleaned):
        path.unlink()
        return f'{path}: removed (setup created it)'
    _write_json(path, cleaned)
    return f"{path}: holds other entries now, so it stays without the hub's entries"


def _settle_toml(path, entry, folder, clean=None):
    """``_settle`` for a TOML file: the hub's marked block taken out, then back to the backup where that matches."""
    path, folder = Path(path), Path(folder)
    saved = folder / 'files' / entry['backup'] if entry.get('backup') else None
    if not path.exists():
        return f'{path}: absent' + (' (its backup stays)' if saved else ', as before')
    text = path.read_text()
    cleaned = _codex_toml_clean(text)
    if saved is not None and saved.is_file() and cleaned.strip() == saved.read_text().strip():
        shutil.copy2(saved, path)
        return f'{path}: restored from the backup'
    if not entry['existed'] and not cleaned.strip():
        path.unlink()
        return f'{path}: removed (setup created it)'
    if cleaned != text:
        path.write_text(cleaned)
        return f"{path}: changed since setup, so your changes stay and only the hub's block was removed"
    return f"{path}: holds no hub block"


def _run(places, command, timeout=120):
    environ = dict(places.environ)
    environ.setdefault('AGY_CLI_DISABLE_AUTO_UPDATE', 'true')
    try:
        done = subprocess.run(command, env=environ, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f'{type(exc).__name__}: {exc}'
    return done.returncode, (done.stdout + done.stderr).strip()


def _must(places, command, what):
    code, said = _run(places, command)
    if code != 0:
        raise SetupError(f"{what} failed ({' '.join(command[1:])}): {said[-600:]}")
    return said


# --- Codex CLI ---------------------------------------------------------------------------------------------------

def _ours(group):
    return isinstance(group, dict) and any(MARK in str(hook.get('command', '')) for hook in group.get('hooks') or []
                                           if isinstance(hook, dict))


def _codex_hook(places, mode, event, status):
    return {'type': 'command', 'command': places.hook_command('codex-cli', mode, event), 'timeout': HOOK_SECONDS,
            'statusMessage': status, 'additionalContextLimit': CODEX_CONTEXT_TOKENS}


def codex_groups(places, mode='always'):
    """The hub's hook groups by event. ``UserPromptSubmit`` takes no matcher."""
    if mode == 'ask':
        return {'UserPromptSubmit': {'hooks': [_codex_hook(places, mode, 'prompt', 'Hermes hub')]},
                'SessionStart': {'matcher': ASK_MATCHER,
                                 'hooks': [_codex_hook(places, mode, 'session', 'Loading Hermes priors')]}}
    return {'SessionStart': {'matcher': SESSION_MATCHER,
                             'hooks': [_codex_hook(places, mode, 'session', 'Loading Hermes priors')]}}


def codex_group(places):
    return codex_groups(places)['SessionStart']


CODEX_EVENTS = ('SessionStart', 'UserPromptSubmit')


def _codex_clean(data):
    if not isinstance(data, dict):
        return data
    hooks = data.get('hooks')
    for event in CODEX_EVENTS:
        if isinstance(hooks, dict) and isinstance(hooks.get(event), list):
            hooks[event] = [group for group in hooks[event] if not _ours(group)]
            if not hooks[event]:
                del hooks[event]
    return data


def _codex_hooks_off(places):
    try:
        import tomllib
        settings = tomllib.loads((places.codex / 'config.toml').read_text())
    except Exception:
        return False
    features = settings.get('features') if isinstance(settings, dict) else None
    return isinstance(features, dict) and features.get('hooks') is False


def codex_files(places):
    return [places.codex / 'hooks.json', places.codex / 'config.toml']


def codex_toml_block(places):
    server = places.tools_server('codex-cli')
    return '\n'.join([TOML_BEGIN, f'[mcp_servers.{SERVER}]', f"command = {json.dumps(server['command'])}",
                      f"args = [{', '.join(json.dumps(a) for a in server['args'])}]",
                      f'tool_timeout_sec = {TOOLS_SECONDS}', TOML_END])


def _codex_toml_clean(text):
    return TOML_BLOCK.sub('\n', text).rstrip('\n') + '\n' if TOML_BLOCK.search(text) else text


def _codex_toml_text(places):
    """config.toml without the hub's block; refused when it names another MCP server ``hermes``."""
    path = places.codex / 'config.toml'
    text = _codex_toml_clean(path.read_text()) if path.exists() else ''
    if re.search(rf'^\s*\[mcp_servers\.{SERVER}\]', text, re.M):
        raise SetupError(f'{path} already has an MCP server named "{SERVER}" that is not the hub\'s: rename or remove '
                         'it first')
    return text


def codex_add_server(places):
    path = places.codex / 'config.toml'
    text = _codex_toml_text(places)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((text.rstrip('\n') + '\n\n' if text.strip() else '') + codex_toml_block(places) + '\n')
    return f'{path}: the MCP server "{SERVER}" (the hub\'s tools, for the sessions you turned the hub on in)'


def codex_setup(places, mode='always'):
    path = places.codex / 'hooks.json'
    data = _read_json(path, {})
    if not isinstance(data, dict) or not isinstance(data.get('hooks', {}), dict):
        raise SetupError(f'{path} has no "hooks" object where Codex expects one; fix it first')
    _codex_toml_text(places)  # refused before anything is written
    hooks = data.setdefault('hooks', {})
    for event in CODEX_EVENTS:
        if not isinstance(hooks.get(event, []), list):
            raise SetupError(f'{path}: hooks.{event} is not a list')
    _codex_clean(data)
    for event, group in codex_groups(places, mode).items():
        hooks.setdefault(event, []).append(group)
    _write_json(path, data)
    served = codex_add_server(places)
    if mode == 'ask':
        done = [f'{path}: a UserPromptSubmit hook that gives the Hermes priors once you ask for your hub in a prompt '
                '("use my Hermes hub"), and a SessionStart hook (compact) that gives them again to those sessions']
    else:
        done = [f'{path}: a SessionStart hook that runs hermes-priors on new, cleared and compacted sessions']
    done.append(served)
    after = ['Open Codex once and trust the hooks: /hooks, then trust each "hermes-priors" hook. Codex runs no new '
             'or changed hook before you trust it, and asks again whenever a hook changes.']
    if _codex_hooks_off(places):
        after.append(f'{places.codex / "config.toml"} turns hooks off ([features] hooks = false): turn them on '
                     'for the priors to run.')
    return done, after


def codex_undo(places, record):
    return []  # nothing of Codex's own to run: the file is settled below


def codex_present(places):
    data = _read_json(places.codex / 'hooks.json', {}) if (places.codex / 'hooks.json').exists() else {}
    hooks = (data.get('hooks') or {}) if isinstance(data, dict) else {}
    return isinstance(hooks, dict) and any(_ours(group) for event in CODEX_EVENTS
                                           for group in (hooks.get(event) or []) if isinstance(hooks.get(event), list))


# --- Claude Code -------------------------------------------------------------------------------------------------

def claude_marketplace(places):
    return places.data / 'claude-marketplace'


def claude_hooks(places, mode='always'):
    def hook(event):
        return [{'type': 'command', 'command': places.hook_command('claude-code', mode, event),
                 'timeout': HOOK_SECONDS}]
    if mode == 'ask':
        return {'UserPromptSubmit': [{'hooks': hook('prompt')}],
                'SessionStart': [{'matcher': ASK_MATCHER, 'hooks': hook('session')}]}
    return {'SessionStart': [{'matcher': SESSION_MATCHER, 'hooks': hook('session')}]}


def claude_write_plugin(places, mode='always'):
    """The local marketplace with the hub's Claude Code plugin; Claude Code copies it to its cache on install."""
    root = claude_marketplace(places)
    plugin = root / 'plugins' / NAME
    _write_json(root / '.claude-plugin' / 'marketplace.json', {
        'name': NAME, 'owner': {'name': 'Hermes hub'}, 'metadata': {'description': 'Hermes in your coding sessions'},
        'plugins': [{'name': NAME, 'source': f'./plugins/{NAME}', 'description': DESCRIPTION, 'version': VERSION}]})
    _write_json(plugin / '.claude-plugin' / 'plugin.json', {
        'name': NAME, 'version': VERSION, 'description': DESCRIPTION, 'author': {'name': 'Hermes hub'}})
    _write_json(plugin / 'hooks' / 'hooks.json', {'description': DESCRIPTION, 'hooks': claude_hooks(places, mode)})
    _write_json(plugin / '.mcp.json', {'mcpServers': {SERVER: places.tools_server('claude-code')}})
    return plugin


def claude_files(places):
    return [places.claude / 'settings.json', places.claude / 'plugins' / 'known_marketplaces.json',
            places.claude / 'plugins' / 'installed_plugins.json']


def _claude_clean(data):
    if not isinstance(data, dict):
        return data
    for key in ('enabledPlugins', 'plugins'):
        if isinstance(data.get(key), dict):
            data[key].pop(CLAUDE_ID, None)
    if isinstance(data.get('extraKnownMarketplaces'), dict):
        data['extraKnownMarketplaces'].pop(NAME, None)
    data.pop(NAME, None)  # known_marketplaces.json is keyed by marketplace name
    if set(data) <= {'version', 'plugins'} and not data.get('plugins'):
        return {}  # installed_plugins.json with no plugin left: Claude Code's empty record
    return data


def _claude_known(places):
    known = _read_json(places.claude / 'plugins' / 'known_marketplaces.json', {})
    return isinstance(known, dict) and NAME in known


def claude_present(places):
    installed = _read_json(places.claude / 'plugins' / 'installed_plugins.json', {})
    plugins = installed.get('plugins') if isinstance(installed, dict) else None
    return isinstance(plugins, dict) and CLAUDE_ID in plugins


def claude_setup(places, mode='always'):
    binary = places.binary('claude-code')
    if not binary:
        raise SetupError('Claude Code (`claude`) is not installed or not on PATH')
    plugin = claude_write_plugin(places, mode)
    _must(places, [binary, 'plugin', 'validate', str(plugin)], 'checking the plugin')
    done = [f'{claude_marketplace(places)}: a local marketplace with the plugin {NAME} (its hooks give the Hermes '
            f'priors {WHEN[mode]}; its MCP server "{SERVER}" the hub\'s tools)']
    if not _claude_known(places):
        _must(places, [binary, 'plugin', 'marketplace', 'add', str(claude_marketplace(places)), '--scope', 'user'],
              'adding the marketplace')
        done.append(f'claude plugin marketplace add {claude_marketplace(places)} --scope user')
    if claude_present(places):  # Claude Code runs its own copy (plugins/cache): installed again, it takes the new one
        _must(places, [binary, 'plugin', 'uninstall', CLAUDE_ID, '--scope', 'user'], 'replacing the earlier copy')
    _must(places, [binary, 'plugin', 'install', CLAUDE_ID, '--scope', 'user'], 'installing the plugin')
    done.append(f'claude plugin install {CLAUDE_ID} --scope user')
    first = ('In a new Claude Code session, ask for it: "use my Hermes hub". Until then the hub stays out of the '
             'session.' if mode == 'ask' else 'Start a new Claude Code session: it begins with the Hermes priors.')
    return done, [first + " This reaches every Claude Code session of yours, including the Claude app's Code tab."]


def claude_undo(places, record):
    binary = places.binary('claude-code')
    if not binary:
        return ["Claude Code is not installed now: its files are settled without Claude Code's own commands"]
    said = []
    for command in ([binary, 'plugin', 'uninstall', CLAUDE_ID, '--scope', 'user'],
                    [binary, 'plugin', 'marketplace', 'remove', NAME, '--scope', 'user']):
        code, output = _run(places, command)
        said.append(f"claude {' '.join(command[1:])}: " + ('done' if code == 0 else f'failed: {output[-300:]}'))
    shutil.rmtree(claude_marketplace(places), ignore_errors=True)
    cache = places.claude / 'plugins' / 'cache' / NAME  # Claude Code's copy, marked orphaned by its uninstall
    if cache.is_dir():
        shutil.rmtree(cache, ignore_errors=True)
        said.append(f'{cache}: removed')
    return said


# --- Antigravity -------------------------------------------------------------------------------------------------

def agy_source(places):
    return places.data / 'antigravity-plugin' / NAME


def agy_installed(places):
    return places.gemini / 'plugins' / NAME


def agy_hooks(places, mode='always'):
    """Ask mode: ``PreInvocation`` (before each model call; the script acts on a turn's first). Antigravity has no
    session-start hook on compaction, and keeps injected system messages in the conversation."""
    event, kind = ('PreInvocation', 'prompt') if mode == 'ask' else ('SessionStart', 'session')
    return {NAME: {event: [{'type': 'command', 'command': places.hook_command('antigravity', mode, kind),
                            'timeout': HOOK_SECONDS}]}}


def agy_write_plugin(places, mode='always'):
    folder = agy_source(places)
    _write_json(folder / 'plugin.json', {'name': NAME, 'version': VERSION, 'description': DESCRIPTION})
    _write_json(folder / 'hooks.json', agy_hooks(places, mode))
    _write_json(folder / 'mcp_config.json', {'mcpServers': {SERVER: places.tools_server('antigravity')}})
    return folder


def agy_files(places):
    return [places.gemini / 'import_manifest.json', places.gemini / 'config.json']


def _agy_clean(data):
    if isinstance(data, dict) and isinstance(data.get('imports'), list):
        data['imports'] = [item for item in data['imports'] if not (isinstance(item, dict) and item.get('name') == NAME)]
        if not data['imports']:
            data['imports'] = None
    return data


def agy_present(places):
    return (agy_installed(places) / 'hooks.json').is_file()


def agy_setup(places, *, ours=False, mode='always'):
    binary = places.binary('antigravity')
    if not binary:
        raise SetupError('Antigravity CLI (`agy`) is not installed or not on PATH')
    if agy_installed(places).exists() and not ours:
        raise SetupError(f'{agy_installed(places)} exists and is not from the hub: move it away first')
    source = agy_write_plugin(places, mode)
    _must(places, [binary, 'plugin', 'validate', str(source)], 'checking the plugin')
    if agy_installed(places).exists():
        _must(places, [binary, 'plugin', 'uninstall', NAME], 'replacing the earlier copy')
    _must(places, [binary, 'plugin', 'install', str(source)], 'installing the plugin')
    if not agy_present(places):
        raise SetupError(f'agy plugin install reported success, but {agy_installed(places)} has no hooks.json')
    first = ('In a new Antigravity conversation, ask for it: "use my Hermes hub".' if mode == 'ask' else
             'Start a new Antigravity conversation: it begins with the Hermes priors.')
    return ([f'agy plugin install {source} → {agy_installed(places)} (its hook gives the Hermes priors '
             f'{WHEN[mode]})'],
            [first + ' The Antigravity app shares ~/.gemini/config, so its conversations work the same way.'])


def agy_undo(places, record):
    binary = places.binary('antigravity')
    said = []
    if binary and agy_installed(places).exists():
        code, output = _run(places, [binary, 'plugin', 'uninstall', NAME])
        said.append('agy plugin uninstall: ' + ('done' if code == 0 else f'failed: {output[-300:]}'))
    if agy_installed(places).exists():  # agy missing, or its uninstall left it: the folder is the hub's own
        shutil.rmtree(agy_installed(places))
        said.append(f'{agy_installed(places)}: removed')
    shutil.rmtree(agy_source(places).parent, ignore_errors=True)
    return said


# --- the commands ------------------------------------------------------------------------------------------------

FILES = {'codex-cli': codex_files, 'claude-code': claude_files, 'antigravity': agy_files}
CLEAN = {'codex-cli': _codex_clean, 'claude-code': _claude_clean, 'antigravity': _agy_clean}
PRESENT = {'codex-cli': codex_present, 'claude-code': claude_present, 'antigravity': agy_present}
UNDO = {'codex-cli': codex_undo, 'claude-code': claude_undo, 'antigravity': agy_undo}


def plan(places, harness, mode=None):
    """What setup would do, in words (``--dry-run``)."""
    harness = canonical(harness)
    record = load_state(places.home).get(harness)
    mode = mode_of(mode or (record or {}).get('mode'))
    lines = [f"Back up to {places.home / 'backups'}/{NAME}-{harness}-<time>/: "
             + ', '.join(str(p) for p in FILES[harness](places))
             if not record else f"Keep the first backup ({record['backup']})",
             f'Mode: {mode}, the priors {WHEN[mode]}']
    if harness == 'codex-cli':
        lines += [f"Put in {places.codex / 'hooks.json'}: {json.dumps(codex_groups(places, mode))}",
                  f"Add to {places.codex / 'config.toml'}:\n{codex_toml_block(places)}"]
    elif harness == 'claude-code':
        lines += [f'Write the local marketplace {claude_marketplace(places)} (plugin {NAME}, hooks: '
                  f'{json.dumps(claude_hooks(places, mode))})',
                  f'claude plugin marketplace add {claude_marketplace(places)} --scope user',
                  f'claude plugin install {CLAUDE_ID} --scope user']
    else:
        lines += [f'Write the plugin {agy_source(places)} (hooks: {json.dumps(agy_hooks(places, mode))})',
                  f'agy plugin install {agy_source(places)} → {agy_installed(places)}']
    return lines


def setup(places, harness, mode=None):
    """Set the hooks up in ``mode``: the one set up before, else ask. Returns {'harness', 'mode', 'backup', 'done',
    'next'}."""
    harness = canonical(harness)
    state = load_state(places.home)
    record = state.get(harness)
    mode = mode_of(mode or (record or {}).get('mode'))
    if record is None:
        folder, files = _backup(places, harness, FILES[harness](places))
        record = {'at': time.time(), 'backup': folder, 'files': files, 'hub': VERSION}
    else:  # files a newer hub changes too (0.3.0: Codex's config.toml) get a backup of their own before any change
        missing = [path for path in FILES[harness](places) if str(path) not in record['files']]
        if missing:
            folder, files = _backup(places, harness, missing)
            record['files'].update({path: dict(entry, folder=folder) for path, entry in files.items()})
    record['plugin_dir'] = str(places.plugin_dir)
    state[harness] = record
    _save_state(places.home, state)  # the backup is recorded before anything changes
    try:
        if harness == 'codex-cli':
            done, after = codex_setup(places, mode)
        elif harness == 'claude-code':
            done, after = claude_setup(places, mode)
        else:
            done, after = agy_setup(places, ours='installed' in record, mode=mode)
        record['mode'] = mode
    finally:
        for path, entry in record['files'].items():
            entry['after'] = _file_digest(path)
        record['installed'] = PRESENT[harness](places)
        record['updated'] = time.time()
        record['hub'] = VERSION
        _save_state(places.home, state)
    return {'harness': harness, 'mode': mode, 'backup': record['backup'], 'done': done, 'next': after}


def undo(places, harness):
    """Take the hook out again; returns {'harness', 'backup', 'done'}."""
    harness = canonical(harness)
    state = load_state(places.home)
    record = state.get(harness)
    if record is None:
        raise SetupError(f'{LABELS[harness]} was not set up by the hub here (nothing in {state_path(places.home)})')
    said = UNDO[harness](places, record)
    for path, entry in record['files'].items():
        settle = _settle_toml if path.endswith('.toml') else _settle
        said.append(settle(path, entry, entry.get('folder') or record['backup'], CLEAN[harness]))
    if PRESENT[harness](places):
        said.append(f"The hub's entry is still there: check {', '.join(map(str, FILES[harness](places)))}")
    else:
        del state[harness]
        _save_state(places.home, state)
    return {'harness': harness, 'backup': record['backup'], 'done': said}


def status(places):
    """Each harness: installed, set up (and when), whether the hub's entry is in its config."""
    state = load_state(places.home)
    found = []
    for harness in HARNESSES:
        record = state.get(harness) or {}
        try:
            present = PRESENT[harness](places)
        except SetupError as exc:
            present = f'unreadable: {exc}'
        found.append({'harness': harness, 'label': LABELS[harness], 'installed': bool(places.binary(harness)),
                      'set_up': bool(record), 'at': record.get('updated') or record.get('at'),
                      'mode': (record.get('mode') or 'always') if record else None,
                      'entry_present': present, 'backup': record.get('backup'),
                      'plugin_dir': record.get('plugin_dir')})
    return found
