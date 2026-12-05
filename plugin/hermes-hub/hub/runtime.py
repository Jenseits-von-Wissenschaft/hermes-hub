"""The hub's servers in the Hermes gateway (HB3): started when the plugin loads there, stopped when it unloads.

Hermes has no gateway-start hook for plugins, so ``start`` runs from ``register`` and acts only in the gateway
process (``gateway.run`` loaded, as Hermes itself tells), never in a Kanban worker, the CLI or ``hermes chat``.
It serves every harness the hub knows, set up or not, so a harness set up later needs no restart. The plugin's
``serving`` setting (Settings → Plugins, or ``hermes plugins config hermes-hub``) is read on each call: off, calls
are refused at once. The switches that say which Hermes tools each harness gets (``tools_<harness>``,
``switches.py``) are read on each call too, and so is each harness's choice (``use_<harness>``, ``use.py``: off, ask
or always). The hooks cannot read config.yaml, so a ``Mirror`` copies the choices into ``use.json`` every few
seconds. Whatever goes wrong here is logged and never stops the gateway or the plugin.
"""
import json
import logging
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from . import harnesses, serve, switches, use
from .harness_kit import context
from .harness_kit import server as kit

log = logging.getLogger(__name__)
STATUS = 'status.json'
_SERVICE = None  # the servers this gateway runs, for /hub json refresh
MIRROR_SECONDS = 3  # how soon the hooks see a choice changed in Settings or on the Hub page


class Mirror:
    """Copies each harness's choice from the plugin settings into ``use.json``, for the hooks."""

    def __init__(self, home, setting, seconds=MIRROR_SECONDS):
        self.home, self.setting, self.seconds = Path(home), setting, seconds
        self.stopped = threading.Event()
        self.thread = None

    def once(self):
        """Write ``use.json`` when the settings say something else; returns whether it wrote."""
        found = use.from_settings(self.home, harnesses.HARNESSES, self.setting)
        if found != use.read(self.home):
            return use.write(self.home, found)
        return False

    def _run(self):
        while not self.stopped.is_set():
            try:
                self.once()
            except Exception:
                log.debug('hermes-hub: copying the choices failed', exc_info=True)
            self.stopped.wait(self.seconds)

    def start(self):
        self.thread = threading.Thread(target=self._run, name='hermes-hub-choices', daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.stopped.set()


def in_gateway(environ=None, modules=None):
    environ = os.environ if environ is None else environ
    modules = sys.modules if modules is None else modules
    return 'gateway.run' in modules and not environ.get('HERMES_KANBAN_TASK')


def status_path(home):
    return Path(home) / serve.DATA / 'serve' / STATUS


def read_status(home):
    try:
        value = json.loads(status_path(home).read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _alive(pid):
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    return True


def _forget_old_sockets(home):
    """The socket folders an earlier gateway left behind, once that gateway is gone."""
    earlier = read_status(home)
    if not earlier or _alive(earlier.get('pid')) and earlier.get('pid') != os.getpid():
        return
    for harness in harnesses.HARNESSES:
        spec = serve.serve_dir(home, harness) / kit.SPEC_NAME
        try:
            folder = Path(json.loads(spec.read_text())['socket']).parent
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if folder.name.startswith('hub-') and str(folder.parent) in ('/tmp', '/private/tmp'):
            shutil.rmtree(folder, ignore_errors=True)


def refresh_catalogue():
    """List the tools the hub can serve afresh (the Hub page's Refresh list); False outside the gateway."""
    if _SERVICE is None:
        return False
    _SERVICE.tools(fresh=True)
    return True


def start(ctx, home=None, *, environ=None, modules=None):
    if not in_gateway(environ, modules):
        return None
    try:
        home = Path(home or context.hermes_home())
        _forget_old_sockets(home)

        def serving():
            try:
                return ctx.get_config('serving', True) is not False
            except Exception:
                return True
        def switched(harness):
            try:
                return switches.clean(ctx.get_config(switches.key(harness), []))
            except Exception:
                return []

        def setting(key):
            return ctx.get_config(key, None)

        def choice(harness):
            return use.from_settings(home, [harness], setting)[harness]
        service = serve.Service(home, harnesses.HARNESSES, serving=serving, switched=switched,
                                choice=choice).start()
        global _SERVICE
        _SERVICE = service
        ctx.on_unload(service.stop)
        mirror = Mirror(home, setting).start()
        ctx.on_unload(mirror.stop)
        status_path(home).write_text(json.dumps({'pid': os.getpid(), 'at': round(time.time(), 3),
                                                 'harnesses': list(service.bridges)}))
        return service
    except Exception:  # never the gateway's problem
        log.exception('hermes-hub: the servers for your sessions did not start')
        return None
