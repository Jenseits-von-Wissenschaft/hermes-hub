"""What a session sees of the user's routed work (HB3 slice 3, ``hermes_routing``): a short status, and what changed.

The hub reaches agent-routing only through routing's own ``routing_workflow`` tool, by Hermes's dispatch (decision
61); this module only shapes routing's ``status`` answer for a harness session:

- **status**: the workflows still running (all of them) and the five that ended last, each with its steps: role,
  route (provider, model, effort), Kanban status, times and a short summary. One workflow in full on request.
- **updates**: what changed since this session last looked: new workflows, a workflow's state, a step's status, with
  the summary of each step that finished.

Standard library only.
"""
import json
import threading
import time

ENDED = frozenset({'COMPLETE', 'STOPPED'})
RECENT_ENDED = 5
SUMMARY_CHARS = 300
FULL_CHARS = 2000
KEEP_SESSIONS = 50


def _when(at):
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(float(at))) if at else None
    except (TypeError, ValueError, OverflowError):
        return None


def _route(route):
    if isinstance(route, dict):
        parts = [str(route[key]) for key in ('harness', 'provider', 'model', 'effort') if route.get(key)]
        return ' / '.join(parts) or None
    return str(route) if route else None


def _cut(text, limit):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def step_rows(workflow, limit=SUMMARY_CHARS, full=False):
    rows = []
    for step_id, step in (workflow.get('steps') or {}).items():
        if not isinstance(step, dict):
            continue
        row = {'id': step_id, 'role': step.get('role'), 'route': _route(step.get('route')),
               'status': 'carried over' if step.get('carried') else step.get('native_status'),
               'started': _when(step.get('started_at')), 'ended': _when(step.get('ended_at')),
               'summary': _cut(step.get('summary'), limit) or None}
        if step.get('decision'):
            row['decision'] = step['decision']
        if full and step.get('outputs'):
            row['outputs'] = _cut(json.dumps(step['outputs'], default=str), limit)
        rows.append({k: v for k, v in row.items() if v not in (None, '')})
    return rows


def workflow_row(workflow, *, full=False):
    row = {'workflow_id': workflow.get('workflow_id'), 'revision': workflow.get('revision'),
           'state': workflow.get('state'), 'mode': workflow.get('mode')}
    if workflow.get('paused'):
        row['paused'] = True
    if workflow.get('reason'):
        row['reason'] = _cut(workflow['reason'], SUMMARY_CHARS)
    row['steps'] = step_rows(workflow, FULL_CHARS if full else SUMMARY_CHARS, full=full)
    return row


def summary(status, workflow_id=None):
    """routing's status answer, shaped for a session: the running workflows and the last that ended, or one."""
    workflows = [w for w in (status.get('workflows') or []) if isinstance(w, dict)]
    if workflow_id:
        found = [w for w in workflows if w.get('workflow_id') == workflow_id]
        if not found:
            return {'error': f'hermes: no workflow {workflow_id} among routing\'s 50 newest'}
        return {'workflow': workflow_row(found[0], full=True)}
    running = [workflow_row(w) for w in workflows if w.get('state') not in ENDED]
    ended = [workflow_row(w) for w in workflows if w.get('state') in ENDED][:RECENT_ENDED]
    answer = {'running': running, 'ended_recently': ended,
              'dispatcher_last_tick': _when(status.get('last_dispatch_tick'))}
    handoffs = [dict(h, created=_when(h.get('created_at'))) for h in status.get('handoffs') or []
                if isinstance(h, dict) and h.get('state') == 'pending']
    if handoffs:
        answer['pending_handoffs'] = [{k: v for k, v in h.items() if k != 'created_at'} for h in handoffs]
    steers = [dict(s, created=_when(s.get('created_at'))) for s in status.get('steers') or []
              if isinstance(s, dict) and s.get('state') == 'pending']
    if steers:  # stops and restarts proposed from sessions (routing 1.27.0), waiting for the user's /routing steer
        answer['pending_steers'] = [{k: v for k, v in s.items() if k != 'created_at'} for s in steers]
    if not running:
        answer['note'] = 'No routed work is running now.'
    return answer


def snapshot(status):
    """{workflow_id: {'state', 'steps': {step: status}}}: what updates compares."""
    found = {}
    for workflow in status.get('workflows') or []:
        if isinstance(workflow, dict) and workflow.get('workflow_id'):
            steps = {sid: (s.get('native_status') if isinstance(s, dict) else None)
                     for sid, s in (workflow.get('steps') or {}).items()}
            found[workflow['workflow_id']] = {'state': workflow.get('state'), 'paused': bool(workflow.get('paused')),
                                              'steps': steps}
    return found


def changes(before, status):
    """What changed between an earlier snapshot and routing's status now."""
    by_id = {w.get('workflow_id'): w for w in status.get('workflows') or [] if isinstance(w, dict)}
    now = snapshot(status)
    found = []
    for workflow_id, current in now.items():
        old = before.get(workflow_id)
        workflow = by_id[workflow_id]
        if old is None:
            found.append({'workflow_id': workflow_id, 'change': 'new', 'state': current['state'],
                          'steps': step_rows(workflow)})
            continue
        if old['state'] != current['state'] or old['paused'] != current['paused']:
            found.append({'workflow_id': workflow_id, 'change': 'state', 'from': old['state'], 'to': current['state'],
                          **({'paused': True} if current['paused'] else {})})
        rows = {row['id']: row for row in step_rows(workflow)}
        for step_id, status_now in current['steps'].items():
            if old['steps'].get(step_id) != status_now:
                item = {'workflow_id': workflow_id, 'step': step_id, 'change': 'step',
                        'from': old['steps'].get(step_id), 'to': status_now}
                row = rows.get(step_id, {})
                for key in ('route', 'summary', 'ended'):
                    if row.get(key):
                        item[key] = row[key]
                found.append(item)
    return found, now


class Watcher:
    """Each session's last look at routing, for updates (in memory: a gateway restart starts afresh)."""

    def __init__(self, keep=KEEP_SESSIONS):
        self.keep = keep
        self.seen = {}  # session -> (when, snapshot)
        self.lock = threading.Lock()

    def look(self, session, status):
        """(changes since this session's last look, or None on its first look) and remember this one."""
        with self.lock:
            before = self.seen.get(session)
            found, now = changes(before[1] if before else {}, status)
            self.seen[session] = (time.time(), now)
            if len(self.seen) > self.keep:
                for old in sorted(self.seen, key=lambda key: self.seen[key][0])[:len(self.seen) - self.keep]:
                    del self.seen[old]
        return (found if before else None), (before[0] if before else None)
