// Hermes hub page for the Hermes desktop app (plugin SDK only): Settings → Hermes hub (HB3 slice 4).
// One row per coding harness with one choice, Off · When I ask · Always (the user's design of 2026-12-04), which
// applies at once: the page writes the plugin's own settings (use_<harness>, tools_<harness>, serving) through
// `plugins.manage`, and the gateway hands the choice to the harness's hooks within seconds. It reads what it shows
// through the app's `slash.exec` RPC ("/hub json"), as routing's page reads "/routing json", so it needs an open chat.
// Setting a harness up or taking the hub out stays in the terminal (hermes hub setup / undo), since both change the
// harness's own files; the page says which command.
import { host, PALETTE_AREA } from '@hermes/plugin-sdk'
import * as sdk from '@hermes/plugin-sdk'  // newer surfaces, read by name so an older app still loads the plugin
import { useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

// A children array written out in place is static (jsxs); lists made with map carry their own keys.
const h = (type, props, key) => (Array.isArray(props?.children) ? jsxs(type, props, key) : jsx(type, props, key))

const ID = 'hermes-hub'
const REFRESH_MS = 15000
const CHANGED_MS = 6000
const FALLBACK_CHOICES = [
  { value: 'off', label: 'Off', meaning: 'sessions get nothing from Hermes' },
  { value: 'ask', label: 'When I ask', meaning: 'say "use my Hermes hub" in a session to bring Hermes in' },
  { value: 'always', label: 'Always', meaning: 'every new session starts with your priors and the Hermes tools' }
]

const line = 'var(--ui-stroke-secondary, #d4d4d8)'
const css = {
  page: { padding: 4, maxWidth: 820, color: 'var(--ui-text-primary, inherit)' },
  card: { border: `1px solid ${line}`, borderRadius: 10, padding: '4px 16px', marginBottom: 14,
          background: 'var(--ui-bg-elevated, transparent)' },
  row: { padding: '12px 0', borderTop: `1px solid ${line}` },
  first: { padding: '12px 0' },
  head: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  name: { fontWeight: 600, fontSize: 14 },
  muted: { color: 'var(--ui-text-secondary, #666)', fontSize: 13, lineHeight: 1.55 },
  hint: { color: 'var(--ui-text-tertiary, var(--ui-text-secondary, #888))', fontSize: 12.5, lineHeight: 1.5, marginTop: 2 },
  warn: { color: 'var(--ui-text-warning, #b45309)', fontSize: 12.5, lineHeight: 1.5, marginTop: 4 },
  seg: { display: 'inline-flex', border: `1px solid ${line}`, borderRadius: 8, overflow: 'hidden', flex: 'none' },
  segButton: { border: 0, borderRadius: 0, padding: '5px 12px', fontSize: 12.5, cursor: 'pointer', background: 'transparent',
               color: 'var(--ui-text-secondary, #666)' },
  segDivider: { borderLeft: `1px solid ${line}` },
  segOn: { background: 'var(--ui-bg-selected, rgba(127, 127, 127, 0.18))', color: 'var(--ui-text-primary, inherit)',
           fontWeight: 600 },
  link: { border: 0, padding: 0, background: 'transparent', color: 'var(--ui-text-link, #2563eb)', cursor: 'pointer',
          fontSize: 13 },
  switch: { width: 34, height: 20, borderRadius: 10, border: 0, position: 'relative', cursor: 'pointer', flex: 'none' },
  knob: { position: 'absolute', top: 2, width: 16, height: 16, borderRadius: '50%', background: '#fff' },
  code: { fontFamily: 'var(--ui-font-mono, monospace)', fontSize: 12 },
  table: { width: '100%', borderCollapse: 'collapse', tableLayout: 'fixed', fontSize: 13 },
  th: { textAlign: 'left', fontWeight: 600, fontSize: 12.5, padding: '8px 6px', borderBottom: `1px solid ${line}`,
        verticalAlign: 'bottom' },
  td: { padding: '6px', borderTop: `1px solid ${line}`, verticalAlign: 'top', lineHeight: 1.45 },
  select: { width: '100%', fontSize: 12.5, padding: '3px 4px', borderRadius: 6, border: `1px solid ${line}`,
            background: 'var(--ui-bg, transparent)', color: 'inherit' }
}

let lastSession = null
function anySession() {
  const id = host.state.focusedSessionId.get() || host.state.activeSessionId?.get?.() || lastSession
  if (id) lastSession = id
  return id
}

async function hubData(refresh = false) {
  const sessionId = anySession()
  if (!sessionId) throw new Error('Open a chat first: this page reads the hub through it.')
  let reply
  try {
    reply = await host.request('slash.exec', { session_id: sessionId, command: refresh ? '/hub json refresh' : '/hub json' })
  } catch (e) {
    throw new Error(String(e?.message || e))
  }
  const text = String(reply?.output ?? reply?.notice ?? '')
  try {
    return JSON.parse(text)
  } catch {
    if (/permission[_ ]denied/i.test(text)) {
      throw new Error('Hermes refused commands from the focused chat ("permission_denied"). Switch to another chat, then Refresh.')
    }
    throw new Error(text || 'The hermes-hub plugin did not answer. Is it enabled, at 0.7.0 or later?')
  }
}

async function hubCommand(command) {
  const sessionId = anySession()
  if (!sessionId) throw new Error('Open a chat first: this page reaches the hub through it.')
  const reply = await host.request('slash.exec', { session_id: sessionId, command })
  return String(reply?.output ?? reply?.notice ?? '')
}

async function writeSettings(values) {
  const reply = await host.request('plugins.manage', { action: 'settings', key: ID, values })
  if (reply && reply.ok === false) throw new Error(reply.error || 'The setting was not saved.')
}

const settingKey = (prefix, harness) => `${prefix}_${harness.replace(/-/g, '_')}`

function ago(at) {
  if (!at) return ''
  const seconds = Math.max(0, Date.now() / 1000 - at)
  if (seconds < 60) return 'just now'
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`
  const days = Math.floor(seconds / 86400)
  return days === 1 ? 'yesterday' : `${days} days ago`
}

function Segmented({ label, value, choices, onChange }) {
  return h('div', { role: 'radiogroup', 'aria-label': label, style: css.seg, children: choices.map((choice, i) => {
    const on = choice.value === value
    return h('button', { type: 'button', role: 'radio', 'aria-checked': on, title: choice.meaning,
      onClick: () => { if (!on) onChange(choice.value) },
      style: { ...css.segButton, ...(i ? css.segDivider : {}), ...(on ? css.segOn : {}) }, children: choice.label }, choice.value)
  }) })
}

function Switch({ on, label, onChange }) {
  return h('button', { type: 'button', role: 'switch', 'aria-checked': on, 'aria-label': label, onClick: () => onChange(!on),
    style: { ...css.switch, background: on ? 'var(--ui-accent, #2563eb)' : 'var(--ui-stroke-secondary, #c4c4c8)' },
    children: h('span', { style: { ...css.knob, left: on ? 16 : 2 } }) })
}

// What a harness may get through hermes_tool, as a table: one row per toolset or tool the gateway can serve (with its
// one line of description), one dropdown per harness. A toolset's row switches all its tools; its tools' rows then
// say so. Connected accounts are one row (read only). The list comes from the gateway; Refresh list asks it afresh.
function ToolTable({ data, onTools, onRefresh, refreshing }) {
  const rows = data.harnesses
  const catalogue = data.catalogue
  const header = h('div', { style: { display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 12 }, children: [
    h('h3', { style: { margin: '18px 0 4px', fontSize: 15 }, children: 'Hermes tools you can switch on' }),
    h('div', { style: css.hint, children: [catalogue && data.catalogue_at ? `Listed ${ago(data.catalogue_at)} · ` : '',
      h('button', { type: 'button', style: { ...css.link, fontSize: 12.5 }, disabled: refreshing, onClick: onRefresh,
        children: refreshing ? 'Listing…' : 'Refresh list' })] })] })
  const note = h('div', { style: css.hint, children: 'A session gets these through hermes_tool once the hub is on in it. hermes_recall is always on. Shell, files, code, memory writes, sending and approvals are never served, so they are not listed.' })
  if (!catalogue) {
    return h('div', { id: 'hub-tools', children: [header, note, h('div', { style: { ...css.muted, marginTop: 8 },
      children: 'The gateway has not listed the tools it can serve yet. Refresh list asks it now.' })] })
  }
  const groups = {}
  for (const tool of catalogue) {
    if (tool.toolset !== 'connections') (groups[tool.toolset || ''] ||= []).push(tool)  // one row, as accounts
  }
  const cell = (row, name, coveredBy) => {
    const on = row.tools.includes(name)
    if (coveredBy && row.tools.includes(coveredBy)) {
      return h('td', { style: css.td, children: h('select', { style: css.select, disabled: true, value: 'set',
        'aria-label': `${name} for ${row.label}`, children: h('option', { value: 'set', children: 'On (toolset)' }) }) }, row.harness)
    }
    return h('td', { style: css.td, children: h('select', { style: css.select, value: on ? 'on' : 'off',
      'aria-label': `${name} for ${row.label}`,
      onChange: e => onTools(row, e.target.value === 'on' ? [...row.tools.filter(t => t !== name), name] : row.tools.filter(t => t !== name)),
      children: [h('option', { value: 'off', children: 'Off' }), h('option', { value: 'on', children: 'On' })] }) }, row.harness)
  }
  const line = (key, label, summary, name, coveredBy, indent) => h('tr', { children: [
    h('td', { style: { ...css.td, paddingLeft: indent ? 22 : 6 }, children: [label,
      summary ? h('div', { style: css.hint, children: summary }) : null] }),
    ...rows.map(row => cell(row, name, coveredBy))] }, key)
  const body = [line('accounts', h('strong', { children: 'Connected accounts' }),
    'Read only: search your connected accounts and run one read action (connections).', 'connections')]
  for (const [toolset, tools] of Object.entries(groups)) {
    const whole = toolset && !(tools.length === 1 && tools[0].name === toolset)  // a toolset of more than itself
    if (whole) {
      body.push(line(`set:${toolset}`, h('span', { children: [h('strong', { children: toolset }), ` · the whole toolset (${tools.length} tools)`] }),
        null, toolset))
    }
    for (const tool of tools) {
      body.push(line(`tool:${tool.name}`, h('span', { style: css.code, children: tool.name }), tool.summary, tool.name,
        whole ? toolset : null, whole))
    }
  }
  const head = rows.map(row => h('th', { style: { ...css.th, width: 112 }, children: [row.label,
    !row.set_up ? h('div', { style: { ...css.hint, fontWeight: 400 }, children: 'not set up' })
      : row.choice === 'off' ? h('div', { style: { ...css.hint, fontWeight: 400 }, children: 'Off now' }) : null] }, row.harness))
  return h('div', { id: 'hub-tools', children: [header, note,
    h('table', { style: { ...css.table, marginTop: 8 }, children: [
      h('thead', { children: h('tr', { children: [h('th', { style: css.th, children: 'Tool or toolset' }), ...head] }) }),
      h('tbody', { children: body })] })] })
}

function HarnessRow({ row, data, first, changed, onChoice }) {
  const [remove, setRemove] = useState(false)
  const choices = data.choices || FALLBACK_CHOICES
  const meaning = (choices.find(c => c.value === row.choice) || {}).meaning || ''
  if (!row.set_up) {
    return h('div', { style: first ? css.first : css.row, children: [
      h('div', { style: css.head, children: [h('div', { style: css.name, children: row.label }),
        h('span', { style: css.muted, children: row.installed ? 'Not set up' : 'Not installed' })] }),
      h('div', { style: css.hint, children: row.installed
        ? ['Set it up in a terminal: ', h('span', { style: css.code, children: `hermes hub setup ${row.harness}` }),
           '. It backs up the harness\'s files first and starts on When I ask.']
        : `${row.label} is not installed on this computer.` })] })
  }
  const facts = [row.last_used ? `used ${ago(row.last_used)}` : 'not used yet',
                 row.sessions_on ? `${row.sessions_on} session${row.sessions_on === 1 ? '' : 's'} on` : '']
  const count = row.tools.length
  return h('div', { style: first ? css.first : css.row, children: [
    h('div', { style: css.head, children: [
      h('div', { style: css.name, children: row.label }),
      h(Segmented, { label: `${row.label} uses the hub`, value: row.choice, choices, onChange: value => onChoice(row, value) })] }),
    h('div', { style: css.muted, children: [facts.filter(Boolean).join(' · '), ' · ',
      h('button', { type: 'button', style: { ...css.link, ...(row.choice === 'off' ? { color: 'var(--ui-text-secondary, #888)' } : {}) },
        onClick: () => document.getElementById('hub-tools')?.scrollIntoView?.({ behavior: 'smooth' }),
        children: `Hermes tools: ${count ? `${count} on` : 'none'} ›` })] }),
    h('div', { style: css.hint, children: !data.serving ? 'Paused: the hub is switched off above.'
      : `${meaning ? meaning[0].toUpperCase() + meaning.slice(1) + '.' : ''}${changed ? ' Applies to new prompts and sessions.' : ''}` }),
    row.hooks_current === false ? h('div', { style: css.warn, children: ['Its hooks are from hub 0.6.0 or earlier. Run ',
      h('span', { style: css.code, children: `hermes hub setup ${row.harness}` }), ' once in a terminal so every choice applies.'] }) : null,
    row.needs_trust && row.choice !== 'off' ? h('div', { style: css.warn,
      children: 'No Codex hook has run since setup. If Codex has not asked yet, open it and trust the hooks in /hooks.' }) : null,
    row.entry_present === false ? h('div', { style: css.warn, children: ['The hub\'s entry is missing from its config. Run ',
      h('span', { style: css.code, children: `hermes hub setup ${row.harness}` }), ' again.'] }) : null,
    h('div', { style: { marginTop: 4 }, children: h('button', { type: 'button', style: { ...css.link, fontSize: 12,
      color: 'var(--ui-text-secondary, #888)' }, 'aria-expanded': remove, onClick: () => setRemove(!remove),
      children: `Remove from ${row.label}…` }) }),
    remove ? h('div', { style: css.hint, children: ['To take the hub out of ', row.label, ', run ',
      h('span', { style: css.code, children: `hermes hub undo ${row.harness}` }),
      ' in a terminal. It restores the harness\'s files from the backups made at setup. To pause it instead, choose Off.'] }) : null
  ] })
}

function Calls({ calls, labels }) {
  if (!calls?.length) return h('div', { style: css.muted, children: 'No calls yet.' })
  return h('div', { children: calls.slice().reverse().map((call, i) => {
    const tool = call.tool + (call.action ? ` (${call.action}${call.inner ? ' ' + call.inner : ''})` : '')
    const what = call.refused ? `refused (${call.refused})` : `${call.ok ? 'ok' : 'failed'}${call.seconds != null ? ` in ${call.seconds} s` : ''}`
    return h('div', { style: css.muted, children: `${labels[call.harness] || call.harness} · ${tool} · ${what} · ${ago(call.at)}` }, i)
  }) })
}

// HB4: the hub sessions kept in Hermes's memory (Hindsight). One switch, and each saved session with Forget, which
// deletes its saved conversation and saves nothing more of it. Never the text itself.
function Saved({ saving, labels, onSaving, onForget, forgetting }) {
  if (!saving) return null
  const rows = saving.saved || []
  return h('div', { children: [
    h('h3', { style: { margin: '18px 0 4px', fontSize: 15 }, children: 'Saved to Hermes' }),
    h('div', { style: css.card, children: [
      h('div', { style: { ...css.first, ...css.head }, children: [
        h('div', { children: [h('div', { style: css.name, children: 'Save hub sessions to your Hermes memory' }),
          h('div', { style: css.hint, children: saving.on
            ? "Sessions where the hub is on are kept in Hindsight every few minutes: your messages and the agent's replies, without tool output or thinking, secrets masked."
            : 'Off: nothing more is saved. What was saved stays until you forget it.' })] }),
        h(Switch, { on: saving.on, label: 'Save hub sessions to your Hermes memory', onChange: onSaving })] }),
      ...rows.map(row => h('div', { style: { ...css.head, borderTop: '1px solid var(--ui-stroke-tertiary, #e5e5e8)', padding: '8px 12px' }, children: [
        h('div', { children: [
          h('div', { style: css.name, children: `${labels[row.harness] || row.harness} · ${String(row.cwd || '').split('/').filter(Boolean).pop() || 'unknown folder'}` }),
          h('div', { style: css.hint, children: `${row.messages} messages, ${ago(row.at)}${row.problem ? ` · last try: ${row.problem}` : ''}` })] }),
        h('button', { type: 'button', style: { ...css.link, fontSize: 12.5 }, disabled: forgetting === row.session,
          onClick: () => onForget(row), children: forgetting === row.session ? 'Forgetting…' : 'Forget' })] }, row.session)),
      rows.length ? null : h('div', { style: { ...css.hint, padding: '8px 12px' }, children: 'No session saved yet.' })] })
  ] })
}

function HubPage() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [changed, setChanged] = useState({})
  const [refreshing, setRefreshing] = useState(false)
  const [forgetting, setForgetting] = useState('')
  const load = (refresh = false) => hubData(refresh).then(found => {
    setData(found)
    setError(refresh && found.refreshed === false ? 'Only the gateway can list its tools afresh; this shows its last list.' : '')
  }).catch(e => setError(String(e?.message || e)))
  const refreshList = () => { setRefreshing(true); load(true).finally(() => setRefreshing(false)) }
  useEffect(() => {
    load()
    const timer = setInterval(() => load(), REFRESH_MS)
    return () => clearInterval(timer)
  }, [])
  if (!data) return h('div', { style: css.page, children: h('div', { style: css.muted, children: error || 'Reading the hub…' }) })

  async function save(values, update) {
    const before = data
    setData({ ...data, ...update(data) })
    try {
      await writeSettings(values)
      setError('')
    } catch (e) {
      setData(before)
      setError(String(e?.message || e))
    }
  }
  const onChoice = (row, value) => {
    save({ [settingKey('use', row.harness)]: value },
      d => ({ harnesses: d.harnesses.map(r => (r.harness === row.harness ? { ...r, choice: value } : r)) }))
    setChanged(c => ({ ...c, [row.harness]: true }))
    setTimeout(() => setChanged(c => ({ ...c, [row.harness]: false })), CHANGED_MS)
  }
  const onTools = (row, tools) => save({ [settingKey('tools', row.harness)]: tools },
    d => ({ harnesses: d.harnesses.map(r => (r.harness === row.harness ? { ...r, tools } : r)) }))
  const onServing = on => save({ serving: on }, () => ({ serving: on }))
  const onSaving = on => save({ writeback: on }, d => ({ writeback: { ...(d.writeback || {}), on } }))
  const onForget = async row => {
    setForgetting(row.session)
    try {
      const said = await hubCommand(`/hub forget ${row.session}`)
      setError(/^Forgot /.test(said) ? '' : said)
      await load()
    } catch (e) {
      setError(String(e?.message || e))
    } finally {
      setForgetting('')
    }
  }
  const labels = Object.fromEntries(data.harnesses.map(r => [r.harness, r.label]))
  const p = data.priors || {}
  return h('div', { style: css.page, children: [
    h('h2', { style: { margin: '0 0 6px', fontSize: 18 }, children: 'Hermes hub' }),
    h('p', { style: { ...css.muted, marginTop: 0 }, children: 'Hermes in your own coding sessions: your working style, memory and a Hindsight search, and the Hermes tools you choose. Choose for each harness when its sessions get them.' }),
    h('div', { style: css.card, children: [
      h('div', { style: { ...css.first, ...css.head }, children: [
        h('div', { children: [h('div', { style: css.name, children: 'Serve Hermes to your coding sessions' }),
          h('div', { style: css.hint, children: data.serving ? 'Each harness below follows its own choice.'
            : 'Paused. Each harness keeps its choice for when you switch this back on.' })] }),
        h(Switch, { on: data.serving, label: 'Serve Hermes to your coding sessions', onChange: onServing })] }),
      ...data.harnesses.map(row => h(HarnessRow, { row, data, first: false, changed: changed[row.harness],
        onChoice }, row.harness))
    ] }),
    h('p', { style: css.hint, children: 'Changes apply to new prompts and sessions, with no restart. In a session, "stop using my Hermes hub" turns it off until you ask again.' }),
    h(ToolTable, { data, onTools, onRefresh: refreshList, refreshing }),
    h('h3', { style: { margin: '18px 0 4px', fontSize: 15 }, children: 'What a session gets' }),
    h('div', { style: css.muted, children: `Working style ${(p.style_chars || 0).toLocaleString()} characters (SOUL.md), memory files ${(p.memory_chars || 0).toLocaleString()} (${(p.memory_files || []).join(', ') || 'none'}), Hindsight recall ${p.recall ? 'on' : 'off'}.` }),
    h('div', { style: css.hint, children: ['The full text for a folder: ', h('span', { style: css.code, children: 'hermes hub priors' }), ' in a terminal.'] }),
    h(Saved, { saving: data.writeback, labels, onSaving, onForget, forgetting }),
    h('h3', { style: { margin: '18px 0 4px', fontSize: 15 }, children: 'Recent calls' }),
    h(Calls, { calls: data.calls, labels }),
    h('div', { style: { ...css.hint, marginTop: 6 }, children: 'Each call is recorded without its arguments or answer.' }),
    h('div', { style: { marginTop: 14, display: 'flex', gap: 10, alignItems: 'center' }, children: [
      h('button', { type: 'button', style: { ...css.link, fontSize: 12.5 }, onClick: () => load(), children: 'Refresh' }),
      error ? h('span', { style: { ...css.muted, color: 'var(--ui-text-danger, #e03131)' }, children: error }) : null] })
  ] })
}

export default {
  id: ID,
  name: 'Hermes hub',
  register(ctx) {
    if (typeof ctx.registerSettingsPage === 'function') {
      ctx.registerSettingsPage({ id: 'hub', title: 'Hermes hub', icon: 'plug', render: () => h(HubPage, {}) })
    }
    const href = sdk.pluginSettingsHref ? sdk.pluginSettingsHref(ID) : '/settings?tab=plugins'
    ctx.register({ id: 'open', area: PALETTE_AREA, data: { id: 'hermes-hub.open', label: 'Hermes hub: which coding harnesses use it',
      run: () => host.navigate(href) } })
  }
}
