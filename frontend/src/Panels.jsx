import { useRef, useState } from 'react'
import { motion } from 'framer-motion'
import { ListChecks, Users, History, Search, RefreshCw, X, LoaderCircle } from 'lucide-react'

export function timestamp(value) {
  if (!value) return 'Time unavailable'
  const utc = /Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z'
  return new Date(utc).toISOString().slice(0, 19).replace('T', ' ') + ' UTC'
}

const icons = { Tasks: ListChecks, 'Team capacity': Users, 'Audit log': History }

export function Tabs({ options, value, change, navigation = false, audit = false }) {
  const layoutId = navigation ? 'nav-tab' : audit ? 'audit-filter-tab' : 'task-status-tab'
  return <div className="tabs" role="group" aria-label={navigation ? 'Workspace' : audit ? 'Audit filter' : 'Task status'}>
    {options.map(option => {
      const Icon = navigation && icons[option]
      return <button key={option} title={option} aria-label={option} aria-pressed={option === value}
        onClick={() => change(option)}>
        {option === value && <motion.span layoutId={layoutId} className="slider"/>}
        {Icon && <Icon/>}<span className="tabName">{option}</span>
      </button>
    })}
  </div>
}

export const statuses = { assigned: 'Assigned', in_progress: 'In progress', completed: 'Completed', unassigned: 'Unassigned' }

export function Badge({ label }) {
  return <span className="pill badge" data-label={label}><i aria-hidden="true"/>{label}</span>
}

export function ExpandSearch({ query, change }) {
  const [expanded, setExpanded] = useState(Boolean(query))
  const input = useRef(null)
  function open() {
    setExpanded(true)
    input.current.focus()
  }
  return <motion.div className="search" initial={false} animate={{ width: expanded || query ? 264 : 36 }}
    onBlur={e => { if (!query && !e.currentTarget.contains(e.relatedTarget)) setExpanded(false) }}
    onKeyDown={e => {
      if (e.key === 'Escape') { change(''); setExpanded(false); e.target.blur() }
    }}>
    <button aria-label="Search tasks" onFocus={open} onClick={open} tabIndex={expanded ? -1 : 0}><Search/></button>
    <input ref={input} aria-label="Search queue" tabIndex={expanded ? 0 : -1}
      placeholder="Title, category or assignee" value={query} onChange={e => change(e.target.value)}
      onFocus={() => setExpanded(true)}/>
    {query && <button aria-label="Clear search" onClick={() => { change(''); input.current.focus() }}><X/></button>}
  </motion.div>
}


export function Actions({ task, busy, update }) {
  if (!['assigned', 'in_progress'].includes(task.status)) return null
  const pending = busy?.id === task.id ? busy.status : null
  return <div className="actions" onClick={e => e.stopPropagation()}>
    {task.status === 'assigned' && <button className="quiet" disabled={!!busy} onClick={() => update(task.id, 'in_progress')}>
      {pending === 'in_progress' && <LoaderCircle className="animate-spin"/>}Start</button>}
    <button className="quiet" disabled={!!busy} onClick={() => update(task.id, 'completed')}>
      {pending === 'completed' && <LoaderCircle className="animate-spin"/>}Complete</button>
  </div>
}

export function Refresh({ refresh, refreshing }) {
  return <button className="quiet refresh" aria-label="Refresh" disabled={refreshing} onClick={() => refresh()}>
    <RefreshCw className={refreshing ? 'animate-spin' : ''}/><span>Refresh</span>
  </button>
}

const columns = {
  Tasks: ['ID', 'Task', 'Tier', 'Estimate', 'Assignee', 'Status', 'Actions'],
  'Team capacity': ['Employee', 'Skill tier', 'Availability', 'Specializations', 'Workload', 'Utilization'],
  'Audit log': ['Timestamp (UTC)', 'Event', 'Actor', 'Details'],
}

function Table({ view, loading, empty, children }) {
  const labels = columns[view]
  return <div className="tableFrame">
    <table aria-label={view} aria-busy={loading}>
      <thead><tr>{labels.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <motion.tbody initial={false} animate={{ opacity: loading ? .65 : 1 }}>
        {loading ? Array.from({ length: 5 }, (_, index) =>
          <tr className="skeleton motion-safe:animate-pulse" key={index}>
            {labels.map(label => <td key={label}><span/></td>)}
          </tr>) : children}
      </motion.tbody>
    </table>
    {!loading && !children.length && <p className="empty">{empty}</p>}
  </div>
}

export function Queue({ tasks, loading, selected, inspect, busy, update, filtered }) {
  return <Table view="Tasks" loading={loading} empty={filtered ? 'No tasks match these filters.' : 'No tasks yet. Use New task to create one.'}>
    {tasks.map(t => <tr key={t.id} className={selected === t.id ? 'selected' : ''} onClick={() => inspect(t.id)}>
      <td><code>#{t.id}</code></td>
      <td><button className="taskTitle" aria-pressed={selected === t.id}>{t.title}</button>
        <span className="tag">{t.category || 'Uncategorized'}</span></td>
      <td><Badge label={t.predicted_tier}/></td>
      <td><code title={t.estimated_minutes + ' minutes'}>{Math.round(t.estimated_minutes)}m</code></td>
      <td>{t.assigned_employee?.full_name || 'Unassigned'}</td>
      <td><Badge label={statuses[t.status]}/></td>
      <td><Actions task={t} busy={busy} update={update}/></td>
    </tr>)}
  </Table>
}

export function Team({ employees, loading }) {
  return <Table view="Team capacity" loading={loading} empty="No employees found.">
    {employees.map(e => {
      const used = e.current_workload_minutes
      const capacity = e.daily_capacity_minutes
      const percent = capacity > 0 ? Math.round(100 * used / capacity) : null
      const near = capacity > 0 && used >= capacity * .8
      return <tr key={e.id} className={e.is_available ? '' : 'unavailable'}>
        <td><strong>{e.full_name}</strong><p>@{e.username}</p></td>
        <td><span className="pill capitalize">{e.skill_tier}</span></td>
        <td><span className={e.is_available ? 'pill' : 'pill muted'}>{e.is_available ? 'Available' : 'Unavailable'}</span></td>
        <td><div className="flex flex-wrap gap-1">{e.specializations ?
          e.specializations.split(',').map((tag,i) => <span className="tag" key={i}>{tag.trim()}</span>) : '—'}</div></td>
        <td><code>{used} / {capacity}m</code></td>
        <td><div className={near ? 'usage near' : 'usage'}>
          <div className="track"><div style={{ width: Math.min(100, percent ?? 0) + '%' }}/></div>
          <code>{percent === null ? '—' : percent + '%'}</code>
          {near && <span className="tag">Near capacity</span>}
        </div></td>
      </tr>
    })}
  </Table>
}

function summary(log) {
  let details
  try { details = JSON.parse(log.details) } catch { return log.details }
  if (!details || typeof details !== 'object') return log.details
  const transition = details.new_status && statuses[details.old_status] + ' → ' + statuses[details.new_status]
  return [details.task_id && '#' + details.task_id, details.title, transition,
    details.predicted_tier, details.estimated_minutes && details.estimated_minutes + ' min',
    details.assigned_employee_id && 'Employee #' + details.assigned_employee_id,
    log.event_type === 'TASK_ESCALATED' && details.assignment_reason].filter(Boolean).join(' · ') || log.details
}


const eventLabels = {
  TASK_ASSIGNED: 'Task assigned', TASK_ESCALATED: 'Task escalated',
  TASK_CLASSIFIED: 'Task classified', TASK_STATUS_CHANGED: 'Status updated',
  USER_LOGIN: 'Signed in', USER_SIGNUP: 'Account created',
}

function eventLabel(code) {
  return eventLabels[code] ?? code[0].toUpperCase() + code.slice(1).toLowerCase().replaceAll('_', ' ')
}

export function Audit({ logs, loading, filter, change }) {
  const visible = logs.filter(log => filter === 'All' || (filter === 'Auth'
    ? /^(USER|AUTH)_/.test(log.event_type) : /^(TASK|ML)_/.test(log.event_type)))
  return <>
    <div className="toolbar"><Tabs audit options={['All', 'Tasks', 'Auth']} value={filter} change={change}/></div>
    <Table view="Audit log" loading={loading} empty="No matching audit entries.">
    {visible.map(log => <tr key={log.id}>
      <td><code>{timestamp(log.timestamp).replace(' UTC','')}</code></td>
      <td><span className="pill">{eventLabel(log.event_type)}</span></td>
      <td>{log.actor}</td>
      <td>{summary(log)}</td>
    </tr>)}
    </Table>
  </>
}
