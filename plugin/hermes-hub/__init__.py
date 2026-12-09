"""Hermes hub: Hermes's context in the user's own coding harness sessions (documented plugin surfaces only)."""


def register(ctx):
    from .hub.cli import register_cli
    from .hub import page, runtime
    result = register_cli(ctx)
    try:
        page.register(ctx)  # /hub and /hub json, for the desktop Hub page
    except Exception:  # an older Hermes without register_command: the page says so
        pass
    runtime.start(ctx)  # the gateway only: the hub's servers for the user's sessions (HB3)
    try:  # HB7: harness models as ordinary models of a Hermes chat, in every process that runs chats
        from .hub import models
        models.register(ctx)
    except Exception:
        pass
    return result
