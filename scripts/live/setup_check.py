#!/usr/bin/env python3
"""Setup, setup again and undo with the real Claude Code and Antigravity CLIs, in scratch homes.

    python3 scripts/live/setup_check.py [--keep]

No model call and no sign-in: only `claude plugin …` (with CLAUDE_CONFIG_DIR) and `agy plugin …` (with HOME) on
scratch folders seeded with settings files, and Codex's hooks.json in a scratch CODEX_HOME. Passes when each
harness's config holds the hub's entry after setup and every seeded file is back byte for byte after undo.
Run it with the Python Hermes runs on (it imports the plugin as Hermes does).
"""
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / 'plugin' / 'hermes-hub'
IGNORED = ('.claude.json', 'backups', 'cache')  # Claude Code's own state and copies, not the user's settings


def load():
    spec = importlib.util.spec_from_file_location('hermes_hub_plugin', PLUGIN / '__init__.py',
                                                  submodule_search_locations=[str(PLUGIN)])
    module = importlib.util.module_from_spec(spec)
    sys.modules['hermes_hub_plugin'] = module
    spec.loader.exec_module(module)
    from hermes_hub_plugin.hub import harnesses
    return harnesses


def snapshot(root):
    found = {}
    for path in sorted(Path(root).rglob('*')):
        if path.is_file() and not any(part in IGNORED for part in path.relative_to(root).parts):
            found[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def check(harnesses, places, harness, root, seeds):
    for relative, text in seeds.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text)
    before = snapshot(root)
    first = harnesses.setup(places, harness)  # ask mode, the default
    present = harnesses.PRESENT[harness](places)
    harnesses.setup(places, harness, 'always')  # again, switching modes
    again = harnesses.PRESENT[harness](places)
    report = harnesses.undo(places, harness)
    after = snapshot(root)
    ok = present and again and before == after and not harnesses.PRESENT[harness](places)
    print(f"{'PASS' if ok else 'FAIL'} {harness}: present after setup {present}, after setup again {again}, "
          f"files back as before {before == after}")
    for line in first['done'] + report['done']:
        print(f'    {line}')
    if before != after:
        print(f'    before: {json.dumps(before, indent=1)}\n    after: {json.dumps(after, indent=1)}')
    return ok


def main():
    harnesses = load()
    scratch = Path(tempfile.mkdtemp(prefix='hub-setup-check-'))
    home = scratch / 'hermes'
    (home / 'memories').mkdir(parents=True)
    (home / 'SOUL.md').write_text('Prefer short answers.\n')
    (home / 'config.yaml').write_text('memory:\n  memory_enabled: true\n')
    user = scratch / 'user'
    environ = dict(os.environ, HOME=str(user), CODEX_HOME=str(user / '.codex'), CLAUDE_CONFIG_DIR=str(user / '.claude'))
    for name in ('claude', 'agy'):  # the real CLIs, found before HOME moves
        found = shutil.which(name) or str(Path.home() / '.local' / 'bin' / name)
        environ['PATH'] = f"{Path(found).parent}:{environ['PATH']}"
    places = harnesses.Places(home, environ=environ, plugin_dir=PLUGIN)
    results = [
        check(harnesses, places, 'codex-cli', user / '.codex', {
            'hooks.json': '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}'}),
        check(harnesses, places, 'claude-code', user / '.claude', {
            'settings.json': '{\n  "model": "opus",\n  "enabledPlugins": {}\n}\n'}),
        check(harnesses, places, 'antigravity', user / '.gemini' / 'config', {
            'import_manifest.json': '{\n  "imports": null\n}', 'config.json': '{"plugins": {"swarm": {"enabled": true}}}'}),
    ]
    if '--keep' in sys.argv:
        print(f'scratch kept: {scratch}')
    else:
        shutil.rmtree(scratch, ignore_errors=True)
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
