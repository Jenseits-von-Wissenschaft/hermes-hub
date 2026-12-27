"""Local compatibility for three Hermes 1.1.1 callers that skip ProviderProfile.

The version above records where this was tested. Check each function independently and let Hermes
answer first, so a release that starts consulting the profile takes precedence automatically.
"""
import inspect
import logging
from functools import wraps

log = logging.getLogger(__name__)


def _fallback(original, lookup, *, persistent=False):
    if getattr(original, '_hermes_hub', False):
        return original
    signature = inspect.signature(original)
    if not {'provider', 'model'} <= signature.parameters.keys() or inspect.iscoroutinefunction(original):
        return original  # an unfamiliar API belongs to Hermes

    @wraps(original)
    def checked(*args, **kwargs):
        answer = original(*args, **kwargs)
        # Only supplement the known empty answers. Preserve new return types.
        if persistent:
            if answer is not False:
                return answer
        elif not isinstance(answer, tuple) or answer:
            return answer
        try:
            route = signature.bind(*args, **kwargs).arguments
            levels = lookup(route.get('provider'), route.get('model'), route.get('base_url'))
            if levels:
                return 'persistent' in levels if persistent else levels
        except Exception:
            log.debug('Hub effort lookup unavailable for %s', original.__name__, exc_info=True)
        return answer

    checked._hermes_hub = True
    return checked


def install(lookup):
    """Keep the provider usable even if a release moves or removes any of these optional helpers."""
    try:
        from agent import reasoning_effort
        reasoning_effort.explicit_route_efforts = _fallback(reasoning_effort.explicit_route_efforts, lookup)
    except Exception:
        log.debug('Hub effort fallback unavailable for chat requests', exc_info=True)
    try:
        from agent import codex_service_tiers
        codex_service_tiers.persistent_offered = _fallback(codex_service_tiers.persistent_offered, lookup, persistent=True)
    except Exception:
        log.debug('Hub Persistent fallback unavailable for the picker', exc_info=True)
    try:
        from hermes_cli import reasoning_persistent
        reasoning_persistent.persistent_available = _fallback(reasoning_persistent.persistent_available, lookup, persistent=True)
    except Exception:
        log.debug('Hub Persistent fallback unavailable for selection', exc_info=True)
