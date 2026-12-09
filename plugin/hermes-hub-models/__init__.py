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
from providers.base import ProviderProfile

NAME = 'hermes-hub'
CATALOG = Path('plugin-data') / 'hermes-hub' / 'models.json'
CONTEXT_WINDOW = 1_000_000  # the harness keeps and summarises its own history; Hermes need not compress the chat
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


def _usage(raw=None):
    raw = raw if isinstance(raw, dict) else {}
    cached = int(raw.get('cache_read_input_tokens') or 0)
    prompt = int(raw.get('input_tokens') or 0) + int(raw.get('cache_creation_input_tokens') or 0) + cached
    completion = int(raw.get('output_tokens') or 0)
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion,
                           prompt_tokens_details=SimpleNamespace(cached_tokens=cached))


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

    def __init__(self, model, pieces):
        self.model, self.pieces, self.closed = model, pieces, False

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
        yield SimpleNamespace(choices=[], model=self.model, usage=_usage(usage))


def _completion(model, pieces):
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
                           usage=_usage(usage), model=model)


class Client:
    HERMES_SKIP_TRANSPORT_WRAP = True
    HERMES_SKIP_ASYNC_WRAP = True
    SUPPORTS_HERMES_TOOL_CALLS = False  # skips Hermes's background reviews of the chat (see the module's note)

    def __init__(self, **kwargs):
        self.api_key = kwargs.get('api_key') or 'hermes-hub'
        self.base_url = kwargs.get('base_url') or 'hub://harness'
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
        if callable(handler):
            pieces = handler(model=model, messages=list(messages or []), tools=list(tools or []),
                             effort=reasoning_effort, info=info)
        else:
            pieces = iter([('text', NOT_LOADED), ('stop', None)])
        return Stream(model, pieces) if stream else _completion(model, pieces)


class Capabilities(dict):
    """Every harness model: tools and reasoning, and a large context window (see CONTEXT_WINDOW)."""

    def get(self, model, default=None):
        return {'supports_tools': True, 'supports_reasoning': True, 'context_window': CONTEXT_WINDOW}


class HubProfile(ProviderProfile):
    turn_handler = None  # hermes-hub sets it (hub/models.py: attach)
    side_handler = None  # and this: Hermes's side jobs on the chat's model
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

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        return [row['id'] for row in self._routes()] or None

    def discover_models(self, **kwargs):
        return [{'id': row['id'], 'label': row.get('label') or row['id']} for row in self._routes()] or None

    def build_api_kwargs_extras(self, *, reasoning_config=None, **context):
        effort = None
        if isinstance(reasoning_config, dict) and reasoning_config.get('enabled') is not False:
            effort = str(reasoning_config.get('effort') or '').strip().lower() or None
        return {}, ({'reasoning_effort': effort} if effort else {})

    def create_client(self, **kwargs):
        return Client(**kwargs)


register_provider(HubProfile(
    name=NAME, display_name='Hermes hub',
    description='Coding harnesses (Claude Code, Codex CLI, Antigravity, DeepSeek Harness, OpenCode) as models of your Hermes chat, with your Hermes prompt, tools and approvals',
    auth_type='external_process', process_command='sh', base_url='hub://harness',
    supports_health_check=False, supports_model_listing=True, supports_streaming=True,
    model_capabilities=Capabilities()))
