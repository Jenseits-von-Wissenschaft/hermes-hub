#!/usr/bin/env python3
"""Install hermes-hub into a Hermes home, or roll an installation back.

Dry run by default: prints every step. Nothing changes without --apply.

    python3 scripts/install.py                       # show the plan for ~/.hermes
    python3 scripts/install.py --apply               # install
    python3 scripts/install.py --rollback BACKUP_DIR --apply

What --apply does:
1. Back up an installed hermes-hub and config.yaml to <home>/backups/hermes-hub-<time>/ (with a manifest).
2. Replace <home>/plugins/hermes-hub with this repository's plugin, and enable it.
3. Install the "Hermes hub" model provider (harness models as ordinary models of a chat, HB7) into
   <home>/plugins/model-providers/hermes-hub-models; Hermes loads it on its next start.
4. Refresh the desktop app's copy of the Hub page (<home>/desktop-plugins/hermes-hub/plugin.js) when the app has made
   one; the app reloads it. Otherwise the app copies plugin/desktop itself.
It never touches a harness's config: `hermes hub setup <harness>` does that, one harness at a time, with its own
backups. Harness hooks already set up run <home>/plugins/hermes-hub/bin/hermes-priors, so they pick up the new copy.
"""
import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / 'plugin' / 'hermes-hub'
PROVIDER = REPO / 'plugin' / 'hermes-hub-models'
NAME = 'hermes-hub'
PROVIDER_PATH = Path('plugins') / 'model-providers' / 'hermes-hub-models'


def hermes(home, *args):
    launcher = shutil.which('hermes') or str(Path.home() / '.local' / 'bin' / 'hermes')
    done = subprocess.run([launcher, *args], env=dict(os.environ, HERMES_HOME=str(home)), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        raise SystemExit(f"failed: hermes {' '.join(args)}\n{done.stdout}{done.stderr}")


def step(apply, text, action):
    print(('• ' if apply else '  would: ') + text)
    if apply:
        action()


def install(args):
    home = Path(args.home).expanduser().resolve()
    if not (home / 'config.yaml').is_file():
        raise SystemExit(f'{home} is not a Hermes home (no config.yaml)')
    backup = home / 'backups' / f"{NAME}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    target = home / 'plugins' / NAME
    provider = home / PROVIDER_PATH
    saved = [p for p in (Path('plugins') / NAME, PROVIDER_PATH, Path('desktop-plugins') / NAME, Path('config.yaml'))
             if (home / p).exists()]

    def back_up():
        for relative in saved:
            destination = backup / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            source = home / relative
            shutil.copytree(source, destination, symlinks=True) if source.is_dir() else shutil.copy2(source, destination)
        (backup / 'manifest.json').write_text(json.dumps({'home': str(home), 'paths': [str(p) for p in saved],
                                                          'installed_before': target.exists(),
                                                          'provider_before': provider.exists()}, indent=2))

    def copy():
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(PLUGIN, target, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))

    def copy_provider():
        if provider.exists():
            shutil.rmtree(provider)
        provider.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(PROVIDER, provider, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))

    print(f'Hermes home: {home}\n')
    step(args.apply, f"back up {', '.join(map(str, saved))} → {backup}", back_up)
    step(args.apply, f'install plugin → {target}', copy)
    step(args.apply, 'enable it in your profile', lambda: hermes(home, 'plugins', 'enable', NAME))
    step(args.apply, f'install the "Hermes hub" model provider (harness models) → {provider}', copy_provider)
    desktop_copy = home / 'desktop-plugins' / NAME
    if (desktop_copy / '.hermes-package.json').exists():  # the desktop app's copy of the plugin's desktop half
        step(args.apply, f"refresh the desktop app's copy {desktop_copy / 'plugin.js'} (the app reloads a saved plugin.js)",
             lambda: shutil.copy2(PLUGIN / 'desktop' / 'plugin.js', desktop_copy / 'plugin.js'))
    print('\nAfterwards, yourself: `hermes hub` shows the status; `hermes hub setup <harness> --dry-run` shows what '
          'setup would change in that harness.')
    if not args.apply:
        print('\nDry run only. Re-run with --apply to install.')


def rollback(args):
    backup = Path(args.rollback).expanduser().resolve()
    manifest = json.loads((backup / 'manifest.json').read_text())
    home = Path(manifest['home'])
    setup = home / 'plugin-data' / NAME / 'setup.json'
    if setup.exists() and json.loads(setup.read_text()):
        print(f'note: harnesses are still set up ({setup}); their hooks need the plugin. Run `hermes hub undo '
              '<harness>` for each before removing the hub.')
    target = home / 'plugins' / NAME
    provider = home / PROVIDER_PATH

    def restore():
        if target.exists():
            shutil.rmtree(target)
        if provider.exists() and not manifest.get('provider_before', True):
            shutil.rmtree(provider)
        for relative in manifest['paths']:
            source, destination = backup / relative, home / relative
            if destination.is_dir() and not destination.is_symlink():
                shutil.rmtree(destination)
            elif destination.exists() or destination.is_symlink():
                destination.unlink()
            shutil.copytree(source, destination, symlinks=True) if source.is_dir() else shutil.copy2(source, destination)
    step(args.apply, f"restore {', '.join(manifest['paths']) or 'nothing'}"
         + ('' if manifest.get('installed_before') else f' and remove {target}'), restore)
    if not args.apply:
        print('\nDry run only. Re-run with --apply to roll back.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--home', default=os.environ.get('HERMES_HOME') or '~/.hermes')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--rollback', metavar='BACKUP_DIR')
    parsed = parser.parse_args()
    rollback(parsed) if parsed.rollback else install(parsed)
