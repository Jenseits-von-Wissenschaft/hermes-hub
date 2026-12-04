"""Hermes hub: Hermes's context in the user's own coding harness sessions (documented plugin surfaces only)."""


def register(ctx):
    from .hub.cli import register_cli
    return register_cli(ctx)
