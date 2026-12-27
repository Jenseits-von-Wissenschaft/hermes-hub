"""The "Hermes hub" entry in Hermes's model menu (hermes-hub 0.12.0, HB7; every harness 0.13.0, HB8): coding harnesses
as ordinary models.

Its models are harness routes ("Opus-5.5-in-Claude-Code": Hermes refuses ids with spaces), as hermes-hub lists them in
``plugin-data/hermes-hub/models.json``. Picking one makes that harness the chat's model; hermes-hub runs it inside the
model call (``hub/models.py``) and this provider only carries the call there and streams back what comes.

- A chat's model call reaches hermes-hub with ``metadata['hermes_hub']`` (the hub's ``llm_request`` middleware adds
  the chat there). The harness's words stream as the answer, its own tools and thinking as reasoning, and its calls
  of Hermes tools as this model's tool calls, which Hermes runs and answers on the next call.
- A call without it is one of Hermes's side jobs, which Hermes sends to the chat's own model as for any model (a chat
  title, compression, a session-search summary): hermes-hub answers it with a one-off run of the harness, no tools, no
  kept session. Without hermes-hub loaded it is refused as a connection error.
- Hermes's background memory and skill reviews are skipped (``SUPPORTS_HERMES_TOOL_CALLS = False``): a review would
  run the harness again on the whole history; a review model set in ``auxiliary.background_review`` still runs them.
- Without hermes-hub loaded, a call says so and nothing runs. It never raises on a chat's call: an error there would
  let Hermes's fallback providers answer with another model.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

from providers import get_provider_profile, register_provider
try:
    from hermes_sdk.providers import ProviderProfile
except ImportError:  # pre-SDK Hermes
    from providers.base import ProviderProfile

from . import effort_compat

NAME = 'hermes-hub'
ENDPOINT = 'hub://harness'
CATALOG = Path('plugin-data') / 'hermes-hub' / 'models.json'
CONTEXT_WINDOW = 1_000_000  # the harness keeps and summarises its own history; Hermes need not compress the chat
IMAGE_TOKENS = 1500  # what one picture is counted as in a chat's size
NOT_LOADED = ('Hermes hub: the hermes-hub plugin is not loaded in this Hermes, so nothing ran. Check `hermes hub`, or '
              'pick another model in the menu.')
DEFAULTS = [{'id': 'Opus-5.5-in-Claude-Code', 'label': 'Opus 5.5 in Claude Code'},
            {'id': 'Sonnet-5.5-in-Claude-Code', 'label': 'Sonnet 5.5 in Claude Code'}]


def _home():
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except Exception:
        return Path(os.environ.get('HERMES_HOME') or Path.home() / '.hermes')


def _size(messages, tools=None):
    """About how many tokens the chat is as Hermes holds it: what Hermes would send to any other model."""
    chars = len(json.dumps(tools, default=str)) if tools else 0
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        content = message.get('content')
        if isinstance(content, str):
            chars += len(content)
        for part in content if isinstance(content, (list, tuple)) else []:
            text = part.get('text') if isinstance(part, dict) else None
            chars += len(text) if isinstance(text, str) else IMAGE_TOKENS * 4
        if message.get('tool_calls'):
            chars += len(json.dumps(message['tool_calls'], default=str))
    return max(1, chars // 4)


def _usage(raw=None, size=None):
    """A reply's tokens, and beside them (``initial_prompt_tokens``, Hermes's field for it) how full the chat is.
    Hermes compresses a chat by that figure, and starts a new one when compressing does not help. A harness works in
    a context of its own, with files and commands Hermes never sees, and shortens it by itself, so its figure would
    make Hermes cut a chat that is short (Dec 9 and Dec 10: 1.4 and 2.2 million tokens read for 42 messages)."""
    raw = raw if isinstance(raw, dict) else {}
    cached = int(raw.get('cache_read_input_tokens') or 0)
    prompt = int(raw.get('input_tokens') or 0) + int(raw.get('cache_creation_input_tokens') or 0) + cached
    completion = int(raw.get('output_tokens') or 0)
    usage = SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=cached))
    if size:
        usage.initial_prompt_tokens = min(prompt, size) if prompt else size
        usage.initial_cached_tokens = min(cached, usage.initial_prompt_tokens)
    return usage


def _chunk(model, *, text=None, thinking=None, tool_calls=None, finish=None):
    delta = SimpleNamespace(role='assistant', content=text, tool_calls=tool_calls, reasoning_content=thinking,
                            reasoning=thinking)
    return SimpleNamespace(choices=[SimpleNamespace(index=0, delta=delta, finish_reason=finish)], model=model,
                           usage=None)


def _call_deltas(calls):
    return [SimpleNamespace(index=i, id=call_id, type='function',
                            function=SimpleNamespace(name=name, arguments=arguments))
            for i, (call_id, name, arguments) in enumerate(calls)]


class Stream:
    """One model call as stream chunks. Hermes closes it when the user stops the turn: the harness stops then."""

    def __init__(self, model, pieces, size=None):
        self.model, self.pieces, self.size, self.closed = model, pieces, size, False

    def close(self):
        if self.closed:
            return
        self.closed = True
        close = getattr(self.pieces, 'close', None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __iter__(self):
        said, usage, finish = False, None, 'stop'
        try:
            for kind, piece in self.pieces:
                if self.closed:
                    return
                if kind == 'text' and piece:
                    said = True
                    yield _chunk(self.model, text=piece)
                elif kind == 'thinking' and piece:
                    yield _chunk(self.model, thinking=piece)
                elif kind == 'tool_calls' and piece:
                    said, finish = True, 'tool_calls'
                    yield _chunk(self.model, tool_calls=_call_deltas(piece))
                elif kind == 'usage':
                    usage = piece
                elif kind == 'stop':
                    break
        except Exception as exc:  # never raise on a chat's call (see the module's note)
            yield _chunk(self.model, text=f'\n\nHermes hub: the model call broke off ({exc}).')
            said = True
        if not said:
            yield _chunk(self.model, text='Hermes hub: no reply came back.')
        yield _chunk(self.model, finish=finish)
        yield SimpleNamespace(choices=[], model=self.model, usage=_usage(usage, self.size))


def _completion(model, pieces, size=None):
    """A non-streaming call: the reply, the harness's own work as reasoning, and any Hermes tool calls."""
    thinking, text, calls, usage = [], [], [], None
    try:
        for kind, piece in pieces:
            if kind == 'text':
                text.append(piece or '')
            elif kind == 'thinking':
                thinking.append(piece or '')
            elif kind == 'tool_calls':
                calls += list(piece or [])
            elif kind == 'usage':
                usage = piece
            elif kind == 'stop':
                break
    except Exception as exc:
        text.append(f'\n\nHermes hub: the model call broke off ({exc}).')
    tool_calls = [SimpleNamespace(id=call_id, type='function', function=SimpleNamespace(name=name, arguments=args))
                  for call_id, name, args in calls] or None
    content = ''.join(text) or (None if tool_calls else 'Hermes hub: no reply came back.')
    message = SimpleNamespace(role='assistant', content=content, tool_calls=tool_calls,
                              reasoning=''.join(thinking) or None, reasoning_content=''.join(thinking) or None,
                              reasoning_details=None)
    return SimpleNamespace(choices=[SimpleNamespace(index=0, message=message,
                                                    finish_reason='tool_calls' if tool_calls else 'stop')],
                           usage=_usage(usage, size), model=model)


class Client:
    HERMES_SKIP_TRANSPORT_WRAP = True
    HERMES_SKIP_ASYNC_WRAP = True
    SUPPORTS_HERMES_TOOL_CALLS = False  # skips Hermes's background reviews of the chat (see the module's note)

    def __init__(self, **kwargs):
        self.api_key = kwargs.get('api_key') or 'hermes-hub'
        self.base_url = kwargs.get('base_url') or ENDPOINT
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.is_closed = False

    def close(self):
        self.is_closed = True

    def _create(self, *, model=None, messages=None, stream=False, metadata=None, reasoning_effort=None, tools=None,
                **extra):
        info = (metadata or {}).get('hermes_hub') if isinstance(metadata, dict) else None
        profile = get_provider_profile(NAME)
        if not isinstance(info, dict) or not info.get('session_id'):
            side = getattr(profile, 'side_handler', None)
            if not callable(side):
                raise ConnectionError('Hermes hub: the hermes-hub plugin is not loaded in this process')
            try:
                text, usage = side(model=model, messages=list(messages or []), effort=reasoning_effort)
            except Exception as exc:  # a side job may fail: Hermes handles that as for any model
                raise ConnectionError(f'Hermes hub: {exc}') from None
            pieces = iter([('text', text), ('usage', usage), ('stop', None)])
            return Stream(model, pieces) if stream else _completion(model, pieces)
        handler = getattr(profile, 'turn_handler', None)
        if isinstance(metadata.get('routed_step'), dict):  # agent-routing's grant for this step (hub/models.py: Step)
            info = dict(info, step=metadata['routed_step'])
        if callable(handler):
            pieces = handler(model=model, messages=list(messages or []), tools=list(tools or []),
                             effort=reasoning_effort, info=info)
        else:
            pieces = iter([('text', NOT_LOADED), ('stop', None)])
        size = _size(messages, tools)
        return Stream(model, pieces, size) if stream else _completion(model, pieces, size)


class Capabilities(dict):
    """Every harness model: tools and reasoning, and a large context window (see CONTEXT_WINDOW)."""

    def get(self, model, default=None):
        return {'supports_tools': True, 'supports_reasoning': True, 'context_window': CONTEXT_WINDOW}


class HubProfile(ProviderProfile):
    turn_handler = None  # hermes-hub sets it (hub/models.py: attach)
    side_handler = None  # and this: Hermes's side jobs on the chat's model
    check_handler = None  # and these, which agent-routing calls: checking a model for its map,
    stop_handler = None  # ending the harness of a step the user stopped,
    note_handler = None  # and a message for a step's agent while it works
    routes_source = None  # and this: the menu, from hermes-hub in this process

    def _routes(self):
        if callable(self.routes_source):
            try:
                return [row for row in self.routes_source() or [] if isinstance(row, dict) and row.get('id')]
            except Exception:
                pass
        try:
            data = json.loads((_home() / CATALOG).read_text())
            rows = [row for row in data.get('routes') or [] if isinstance(row, dict) and row.get('id')]
            if rows:
                return rows
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return list(DEFAULTS)

    def refresh_efforts(self, rows):
        """Publish a complete per-profile snapshot when Hub lists models, never during an effort lookup."""
        levels = {}
        for row in rows:
            if not isinstance(row, dict) or row.get('harness') != 'codex-cli' or row.get('fixed_effort'):
                continue
            efforts = row.get('efforts')
            if not isinstance(efforts, (list, tuple)) or not all(isinstance(e, str) for e in efforts):
                continue
            efforts = tuple(efforts)
            for field in ('id', 'label', 'model'):
                if row.get(field):
                    levels[str(row[field]).casefold()] = efforts
        self._efforts = levels

    def supported_reasoning_efforts(self, model):
        """ProviderProfile hook. Unknown is None, known with no levels is an empty tuple."""
        return getattr(self, '_efforts', {}).get(str(model or '').strip().casefold())

    def invalidate_catalog_cache(self):
        self.refresh_efforts(self._routes())

    def _menu(self):
        # A catalog written by an older Hermes can still contain the old, pinned second entry.
        rows = self._routes()
        self.refresh_efforts(rows)
        try:
            from hermes_constants import VALID_REASONING_EFFORTS
        except ImportError:
            return rows
        if 'persistent' not in VALID_REASONING_EFFORTS:
            return rows
        capable = {r.get('model') for r in rows if r.get('harness') == 'codex-cli'
                   and 'persistent' in (r.get('efforts') or [])}
        return [r for r in rows if not (r.get('harness') == 'codex-cli' and r.get('model') in capable
                                        and r.get('fixed_effort') == 'persistent')]

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        return [row['id'] for row in self._menu()] or None

    def discover_models(self, **kwargs):
        return [{'id': row['id'], 'label': row.get('label') or row['id']} for row in self._menu()] or None

    def build_api_kwargs_extras(self, *, reasoning_config=None, **context):
        effort = None
        if isinstance(reasoning_config, dict) and reasoning_config.get('enabled') is not False:
            effort = str(reasoning_config.get('effort') or '').strip().lower() or None
        return {}, ({'reasoning_effort': effort} if effort else {})

    def create_client(self, **kwargs):
        return Client(**kwargs)


def _codex_levels(provider, model, base_url=None):
    # The chat-completions transport rechecks the endpoint under "custom", without the provider name.
    if provider != NAME and not (provider == 'custom' and str(base_url or '').rstrip('/') == ENDPOINT):
        return None
    # Resolve against the active home on every call. A gateway can serve several different homes.
    profile = get_provider_profile(NAME)
    if getattr(profile, 'base_url', None) == ENDPOINT:
        return profile.supported_reasoning_efforts(model)
    return None


_profile = HubProfile(
    name=NAME, display_name='Hermes hub',
    description='Coding harnesses (Claude Code, Codex CLI, Antigravity, DeepSeek Harness, OpenCode) as models of your Hermes chat, with your Hermes prompt, tools and approvals',
    auth_type='external_process', process_command='sh', base_url=ENDPOINT,
    supports_health_check=False, supports_model_listing=True, supports_streaming=True,
    model_capabilities=Capabilities())
if hasattr(_profile, 'setup_reasoning_efforts'):
    _profile.setup_reasoning_efforts = _profile.supported_reasoning_efforts
_profile.invalidate_catalog_cache()
register_provider(_profile)
effort_compat.install(_codex_levels)
