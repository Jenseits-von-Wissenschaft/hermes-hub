"""Which Hermes tools the user switched on for each harness, and the list of tools the hub can serve.

- **Switches.** One plugin setting per harness, ``tools_codex_cli``, ``tools_claude_code``, ``tools_antigravity`` and
  ``tools_opencode`` (Settings → Plugins → hermes-hub, or ``hermes hub tools <harness> on|off <name>``), each a list. An entry names a
  tool (``vision_analyze``), a whole toolset (``web``, ``mcp-obsidian``) or ``connections`` (connected accounts, read
  only). All start empty: only ``hermes_recall`` is on until the user switches more on (decision 54).
- **Catalogue.** The gateway writes the tools it can serve to ``serve/catalogue.json`` (name, toolset, one line of
  description), so ``hermes hub tools`` can list them without loading Hermes's tools itself. Only tools the kit's
  rules allow (``harness_kit/rules.bridgeable``) are in it: never shell, files, code, subagents, memory writes, skills,
  scheduled jobs, sending or approvals.

Standard library only.
"""
import json
import os
import re
import time
from pathlib import Path

DATA = Path('plugin-data') / 'hermes-hub'
CATALOGUE = 'catalogue.json'
CONNECTIONS = 'connections'  # kit rules.CONNECTIONS
CONNECTION_TOOLS = ('connections_search', 'connections_read')  # kit rules.CONNECTION_TOOLS
SUMMARY_CHARS = 160


def key(harness):
    """The plugin setting that holds a harness's switches: ``tools_claude_code`` for ``claude-code``."""
    return 'tools_' + harness.replace('-', '_')


def clean(value):
    """A setting's value as a list of names (a list, or one comma-separated string), in order, no repeats."""
    if isinstance(value, str):
        value = value.split(',')
    if not isinstance(value, (list, tuple)):
        return []
    found = []
    for item in value:
        name = str(item).strip()
        if name and name not in found:
            found.append(name)
    return found


def summary(description):
    """The first sentence of a tool's description, at most ``SUMMARY_CHARS``."""
    text = ' '.join(str(description or '').split())
    first = re.split(r'(?<=[.!?])\s', text, maxsplit=1)[0]
    return first if len(first) <= SUMMARY_CHARS else first[:SUMMARY_CHARS - 1].rstrip() + '…'


def catalogue_path(home):
    return Path(home) / DATA / 'serve' / CATALOGUE


def write_catalogue(home, tools):
    """Record the tools the gateway can serve: [{'name', 'toolset', 'summary'}]."""
    rows = sorted(({'name': t['name'], 'toolset': t.get('toolset') or '', 'summary': summary(t.get('description'))}
                   for t in tools), key=lambda row: (row['toolset'], row['name']))
    target = catalogue_path(home)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        spare = target.with_name(f'.{target.name}.{os.getpid()}')
        spare.write_text(json.dumps({'at': round(time.time(), 3), 'tools': rows}))
        os.replace(spare, target)
    except OSError:
        pass


def read_catalogue(home):
    """{'at', 'tools': [...]}, or None before a gateway with hub 0.4.0 has written it."""
    try:
        value = json.loads(catalogue_path(home).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or not isinstance(value.get('tools'), list):
        return None
    return value


def resolve(switches, tools):
    """The tool names a harness's switches turn on, among ``tools`` ({name: {'toolset', ...}}).

    A switch names a tool or a toolset; ``connections`` turns on the two connected-account tools. Names the hub
    cannot serve (not in ``tools``) turn nothing on."""
    on = []
    for switch in clean(switches):
        if switch == CONNECTIONS:
            names = list(CONNECTION_TOOLS)
        elif switch in tools:
            names = [switch]
        else:
            names = sorted(name for name, tool in tools.items() if tool.get('toolset') == switch)
        on += [name for name in names if name not in on]
    return on


def known(name, rows):
    """Whether a switch names something in the catalogue's rows: a tool, a toolset or ``connections``."""
    return name == CONNECTIONS or any(name in (row.get('name'), row.get('toolset')) for row in rows)
