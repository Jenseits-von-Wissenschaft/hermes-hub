"""The hub's servers in the Hermes gateway (HB3): started when the plugin loads there, stopped when it unloads.

Hermes has no gateway-start hook for plugins, so ``start`` runs from ``register`` and acts only in the gateway
process (``gateway.run`` loaded, as Hermes itself tells), never in a Kanban worker, the CLI or ``hermes chat``.
It serves every harness the hub knows, set up or not, so a harness set up later needs no restart. The plugin's
``serving`` setting (Settings → Plugins, or ``hermes plugins config hermes-hub``) is read on each call: off, calls
are refused at once. The switches that say which Hermes tools each harness gets (``tools_<harness>``,
``switches.py``) are read on each call too. Whatever goes wrong here is logged and never stops the gateway or the plugin.
"""
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

from . import harnesses, serve, switches
from .harness_kit import context
from .harness_kit import server as kit

log = logging.getLogger(__name__)
STATUS = 'status.json'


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
        service = serve.Service(home, harnesses.HARNESSES, serving=serving, switched=switched).start()
        ctx.on_unload(service.stop)
        status_path(home).write_text(json.dumps({'pid': os.getpid(), 'at': round(time.time(), 3),
                                                 'harnesses': list(service.bridges)}))
        return service
    except Exception:  # never the gateway's problem
        log.exception('hermes-hub: the servers for your sessions did not start')
        return None
