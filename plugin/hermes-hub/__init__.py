"""Hermes hub: Hermes's context in the user's own coding harness sessions (documented plugin surfaces only)."""


def register(ctx):
    from .hub.cli import register_cli
    from .hub import runtime
    result = register_cli(ctx)
    runtime.start(ctx)  # the gateway only: the hub's servers for the user's sessions (HB3)
    return result
