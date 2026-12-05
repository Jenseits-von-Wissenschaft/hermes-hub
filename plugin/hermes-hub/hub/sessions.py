"""The sessions the user turned the hub on in (ask mode), and which harness session a process belongs to.

The prompt hook records a session as on when the user asks for the hub ("use my Hermes hub"): the harness's own
session id, and the harness process the session runs in. HB3's server uses the second to tell whether an MCP call
comes from a session that is on: the hook and the harness's MCP server are both children of the same harness
process (probed on 2026-12-04 with Claude Code 2.1.332, Codex CLI 0.171.0 and Antigravity CLI 1.5.24), so the
nearest ancestor named like the harness (``PROCESS_NAMES``), with its start time against a reused pid, names the
session. The Antigravity app runs many conversations in one process; there the conversation id that Antigravity
sends with each MCP call names it instead. OpenCode runs every session in one background service, so only the
session id it sends with each MCP call (``ai.opencode/sessionID``) names one, and the hub records no process for it.

Standard library only: the hook runs this on whatever python3 it finds, without Hermes.
"""
import json
import os
import subprocess
import time
from pathlib import Path

DATA = Path('plugin-data') / 'hermes-hub'
NAME = 'sessions.json'
KEEP = 300  # the newest sessions kept
DAYS = 30
HOPS = 8  # ancestors looked at
PROCESS_NAMES = {'claude-code': ('claude',), 'codex-cli': ('codex',), 'antigravity': ('agy',)}


def path(home):
    return Path(home) / DATA / NAME


def key(harness, payload):
    """The harness's own id of the session: Codex CLI and Claude Code ``session_id``, Antigravity ``conversationId``."""
    value = payload.get('conversationId') if harness == 'antigravity' else payload.get('session_id')
    return f'{harness}:{str(value)[:120]}' if value else None


def load(home):
    try:
        value = json.loads(path(home).read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}


def is_on(home, session):
    entry = load(home).get(session) if session else None
    return bool(entry) and not entry.get('stopped')


def stopped(home, session):
    """Whether the user turned the hub off in this session ("stop using my Hermes hub")."""
    entry = load(home).get(session) if session else None
    return bool(entry and entry.get('stopped'))


def process_of(pid):
    """(parent pid, start time, command name) of a process, or None."""
    try:
        done = subprocess.run(['ps', '-o', 'ppid=,lstart=,comm=', '-p', str(int(pid))], capture_output=True, text=True,
                              timeout=5, env={'LC_ALL': 'C', 'PATH': '/bin:/usr/bin'})
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    parts = done.stdout.split()
    if len(parts) < 7 or not parts[0].isdigit():
        return None
    return int(parts[0]), ' '.join(parts[1:6]), os.path.basename(' '.join(parts[6:]))


def harness_process(harness, pid=None):
    """{'pid', 'started'} of the nearest ancestor of ``pid`` (this process by default) named like the harness."""
    names = PROCESS_NAMES.get(harness, ())
    if not names:  # OpenCode: one background service runs every session, so its process names none of them
        return None
    pid = os.getpid() if pid is None else int(pid)
    for _ in range(HOPS):
        if pid <= 1:
            return None
        found = process_of(pid)
        if found is None:
            return None
        parent, started, name = found
        if name in names:
            return {'pid': pid, 'started': started}
        pid = parent
    return None


def turn_on(home, session, *, harness, cwd, process=None, now=None):
    """Record that the user turned the hub on in this session (the newest ``KEEP``, for ``DAYS``)."""
    _record(home, session, harness=harness, cwd=cwd, process=process, now=now)


def turn_off(home, session, *, harness, cwd, process=None, now=None):
    """Record that the user turned the hub off in this session: it stays off, under Always too, until they ask
    for it again."""
    _record(home, session, harness=harness, cwd=cwd, process=process, now=now, stopped=True)


def _record(home, session, *, harness, cwd, process=None, now=None, stopped=False):
    if not session:
        return
    now = now or time.time()
    found = {k: v for k, v in load(home).items() if now - float(v.get('at') or 0) < DAYS * 86400}
    entry = {'at': round(now, 3), 'harness': harness, 'cwd': str(cwd)[:300]}
    if process:
        entry['process'] = process
    if stopped:
        entry['stopped'] = True
    found[session] = entry
    kept = dict(sorted(found.items(), key=lambda item: item[1]['at'])[-KEEP:])
    target = path(home)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        spare = target.with_name(f'.{target.name}.{os.getpid()}')
        spare.write_text(json.dumps(kept))
        os.replace(spare, target)
    except OSError:
        pass


def on_for_process(home, harness, process):
    """Whether a session the user turned the hub on in runs in this harness process ({'pid', 'started'})."""
    return entry_for_process(home, harness, process) is not None


def entry_for_process(home, harness, process):
    """The newest session the user turned the hub on in that runs in this harness process, or None (also when the
    newest one there was turned off)."""
    if not process:
        return None
    found = [entry for entry in load(home).values() if entry.get('harness') == harness and entry.get('process') == process]
    newest = max(found, key=lambda entry: float(entry.get('at') or 0)) if found else None
    return None if not newest or newest.get('stopped') else newest
