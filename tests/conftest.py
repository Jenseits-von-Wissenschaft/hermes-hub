import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin' / 'hermes-hub'
BIN = Path(__file__).with_name('bin')
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _load_plugin_package():
    """Import the plugin directory as a package, the way Hermes's loader namespaces it."""
    name = 'hermes_hub_plugin'
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, PLUGIN / '__init__.py',
                                                  submodule_search_locations=[str(PLUGIN)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_load_plugin_package()

SOUL = 'You are Hermes Agent, a helpful assistant.\nPrefer short answers. Verify before claiming.'
USER = 'The user writes Python and runs Hermes with routing.'
MEMORY = 'Repos are private; push only when asked.'


def make_home(root, *, soul=SOUL, user=USER, memory=MEMORY, config='memory:\n  memory_enabled: true\n'):
    home = Path(root)
    (home / 'memories').mkdir(parents=True, exist_ok=True)
    if soul is not None:
        (home / 'SOUL.md').write_text(soul)
    if user is not None:
        (home / 'memories' / 'USER.md').write_text(user)
    if memory is not None:
        (home / 'memories' / 'MEMORY.md').write_text(memory)
    (home / 'config.yaml').write_text(config)
    return home


@pytest.fixture
def home(tmp_path):
    return make_home(tmp_path / 'hermes')


@pytest.fixture(autouse=True)
def _no_real_homes(monkeypatch, tmp_path):
    """Never the user's Hermes home, harness configs or recall in tests."""
    from hermes_hub_plugin.hub.harness_kit import context
    monkeypatch.setattr(context, 'hermes_home', lambda: tmp_path / 'no-hermes-home')
    monkeypatch.delenv('HERMES_ROUTED_STEP', raising=False)
    for name in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'HERMES_HOME'):
        monkeypatch.delenv(name, raising=False)
    yield
