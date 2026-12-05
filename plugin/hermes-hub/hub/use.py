"""Whether each harness uses the hub: Off, When I ask or Always (0.7.0; the user's design of 2026-12-04).

- **off**: sessions get nothing. The hooks print nothing, and the harness's ``hermes`` server answers that the hub
  is off for that harness. The server stays listed in the harness, so turning it back on is instant (the user's
  choice).
- **ask** (the default): nothing until a prompt says "use my Hermes hub", then the priors and the tools for the rest
  of that session.
- **always**: the priors at every new, cleared or compacted session, which counts as on from its start.

A prompt that says "stop using my Hermes hub" turns the hub off for the rest of that session, under ask or always.

Where the choice lives: the plugin setting ``use_<harness>`` (Settings → Plugins → hermes-hub, ``hermes hub use``).
The hooks run without Hermes and cannot read config.yaml, so the gateway copies the choices into
``plugin-data/hermes-hub/use.json`` every few seconds and ``hermes hub use`` writes both. With no ``use.json`` (no
gateway has run 0.7.0), a hook goes by the mode its command names, then by the mode ``setup.json`` keeps.

Standard library only: the hook runs this on whatever python3 it finds, without Hermes.
"""
import json
import os
import time
from pathlib import Path

DATA = Path('plugin-data') / 'hermes-hub'
NAME = 'use.json'
SETUP = 'setup.json'  # harnesses.state_path
CHOICES = ('off', 'ask', 'always')
DEFAULT = 'ask'
LABELS = {'off': 'Off', 'ask': 'When I ask', 'always': 'Always'}
MEANING = {'off': 'sessions get nothing from Hermes',
           'ask': 'say "use my Hermes hub" in a session to bring Hermes in',
           'always': 'every new session starts with your priors and the Hermes tools'}


def key(harness):
    """The plugin setting that holds a harness's choice: ``use_claude_code`` for ``claude-code``."""
    return 'use_' + harness.replace('-', '_')


def clean(value):
    """A choice, or None for anything else. YAML reads a bare ``off`` as false, so false is off."""
    if value is False:
        return 'off'
    value = str(value or '').strip().lower()
    return value if value in CHOICES else None


def path(home):
    return Path(home) / DATA / NAME


def read(home):
    """{harness: choice} from ``use.json``; {} before anything wrote it."""
    try:
        value = json.loads(path(home).read_text())
    except (OSError, ValueError):
        return {}
    choices = value.get('choices') if isinstance(value, dict) else None
    if not isinstance(choices, dict):
        return {}
    return {str(harness): clean(choice) for harness, choice in choices.items() if clean(choice)}


def write(home, choices):
    """Record every harness's choice at once (atomic). Returns whether it wrote."""
    target = path(home)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        spare = target.with_name(f'.{target.name}.{os.getpid()}')
        spare.write_text(json.dumps({'at': round(time.time(), 3),
                                     'choices': {h: c for h, c in sorted(choices.items()) if clean(c)}}))
        os.replace(spare, target)
        return True
    except OSError:
        return False


def set_one(home, harness, choice):
    choices = read(home)
    choices[harness] = clean(choice) or DEFAULT
    return write(home, choices)


def setup_mode(home, harness):
    """The mode ``hermes hub setup`` kept for a harness (ask or always), or None."""
    try:
        record = json.loads((Path(home) / DATA / SETUP).read_text()).get(harness)
    except (OSError, ValueError, AttributeError):
        return None
    return clean(record.get('mode')) if isinstance(record, dict) else None


def choice(home, harness, fallback=None):
    """The harness's choice: ``use.json``, else ``fallback`` (the mode an older hook command names), else the mode
    setup kept, else ask."""
    return read(home).get(harness) or clean(fallback) or setup_mode(home, harness) or DEFAULT


def from_settings(home, harnesses, setting):
    """Every harness's choice from the plugin settings (``setting(key)``, None when unset), else the mode setup
    kept, else ask: what the gateway copies into ``use.json``."""
    found = {}
    for harness in harnesses:
        try:
            value = clean(setting(key(harness)))
        except Exception:
            value = None
        found[harness] = value or setup_mode(home, harness) or DEFAULT
    return found
