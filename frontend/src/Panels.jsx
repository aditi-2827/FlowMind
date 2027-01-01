import { minutes } from './lib/minutes'
import { useMemo } from 'react'
import { motion } from 'framer-motion'
import { ChevronDown, MessageSquare, RefreshCw, LoaderCircle } from 'lucide-react'

import { Deadline, timestamp } from './Deadline'

function Tabs({ options, value, change }) {
  return <div className="tabs" role="group" aria-label="Audit filter">
    {options.map(option => {
      return <button key={option} title={option} aria-label={option} aria-pressed={option === value}
        onClick={() => change(option)}>
        {option === value && <motion.span layoutId="audit-filter-tab" className="slider"/>}
        <span className="tabName">{option}</span>
      </button>
    })}
  </div>
}

export const statuses = { backlog: 'Backlog', in_review: 'In review', assigned: 'Assigned', in_progress: 'In progress', completed: 'Completed', unassigned: 'Escalated' }

export function Badge({ label }) {
  return <span className="pill badge" data-label={label}><i aria-hidden="true"/>{label}</span>
}

export function Actions({ task, busy, update, taskAccess }) {
  const { isAssignee, isReviewer, reviewLabel } = taskAccess(task)
  if (['assigned', 'in_progress'].includes(task.status) && !isAssignee) {
    return <span className="pill">{statuses[task.status]}</span>
  }
  if (task.status === 'in_review' && !isReviewer) return <span className="pill">{reviewLabel}</span>
  const action = {
    assigned: ['Start work', 'in_progress'],
    in_progress: ['Submit for review', 'in_review'],
    in_review: ['Approve', 'completed'],
  }[task.status]
  if (!action) return null
  return <div className="actions" onClick={e => e.stopPropagation()}>
    <button className="quiet" disabled={!!busy} onClick={() => update(task.id, action[1])}>
      {busy === 'task-' + task.id && <LoaderCircle className="animate-spin"/>}{action[0]}
    </button>
  </div>
}

export function Refresh({ refresh, refreshing }) {
  return <button className="quiet refresh" aria-label="Refresh" disabled={refreshing} onClick={() => refresh()}>
    <RefreshCw className={refreshing ? 'animate-spin' : ''}/><span>Refresh</span>
  </button>
}

const columns = {
  'Team capacity': ['Employee', 'Skill tier', 'Availability', 'Specializations', 'Active tasks', 'Workload', 'Utilization'],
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

export function Initials({ name }) {
  const parts = name.trim().split(/\s+/)
  return <span className="initials" title={name}>{(parts[0][0] + (parts.length > 1 ? parts.at(-1)[0] : '')).toUpperCase()}</span>
}

export function Ticket({ task: t, inspect, spaces, selected, list = true, children, ...actions }) {
  const name = t.assigned_employee?.full_name
  const space = spaces.find(s => s.id === t.space_id)
  return <article className={'ticket' + (selected === t.id ? ' chosen' : '')} onClick={() => inspect(t.id)}>
    <code>FM-{t.id}</code>
    <span className="ticketMeta">
      <span className="tag capitalize">{t.work_type}</span>
      {space && <code>{space.key}</code>}
      {t.is_blocked && <span className="pill">Blocked</span>}
      {t.comment_count > 0 && <span className="flex items-center gap-1"><MessageSquare/>{t.comment_count}</span>}
    </span>
    <button className="subject" aria-pressed={selected === t.id}>{t.title}</button>
    <Badge label={t.predicted_tier}/>
    <span className="timing"><code>{minutes(t.estimated_minutes)}m</code><Deadline task={t}/></span>
    <span className="owner">{name ? <><Initials name={name}/>{list && name}</> : statuses[t.status]}</span>
    {children || <Actions task={t} {...actions}/>}
  </article>
}

export function Tickets({ list, tasks, filter, ...props }) {
  const groups = useMemo(() => {
    const result = { assigned: [], in_progress: [], in_review: [], completed: [] }
    for (const task of tasks) (result[task.status] ??= []).push(task)
    return result
  }, [tasks])
  const order = ['assigned', 'in_progress', 'in_review', 'completed']
  if (props.admin && (groups.unassigned || filter === 'Escalated')) order.unshift('unassigned')
  if (list && props.admin) order.unshift('backlog')
  return <div className={list ? 'groups' : 'board'}>
    {order.map(status => {
      const group = groups[status] || []
      return <details key={status} open className="lane">
        <summary><ChevronDown/>{statuses[status]} <code>{group.length}</code></summary>
        {!group.length && <p className="vacant">No tasks</p>}
        {group.map(t => <Ticket key={t.id} task={t} list={list} {...props}/>)}
      </details>
    })}
  </div>
}

export function Team({ employees, loading, tasks, inspect, availability, busy, compact = false }) {
  return <section className={compact ? 'capacity' : 'roster'}>
    {compact && <h2>Team capacity</h2>}
    <Table view="Team capacity" loading={loading} empty="No employees found.">
    {employees.map(e => {
      const used = e.current_workload_minutes
      const capacity = e.daily_capacity_minutes
      const percent = capacity > 0 ? Math.round(100 * used / capacity) : null
      const near = capacity > 0 && used >= capacity * .8
      return <tr key={e.id} className={e.is_available ? '' : 'unavailable'}>
        <td><strong>{e.full_name}</strong><p>@{e.username}</p></td>
        <td><span className="pill capitalize">{e.skill_tier}</span></td>
        <td><button className={e.is_available ? 'pill' : 'pill muted'} role="switch"
          aria-checked={e.is_available} disabled={!!busy} onClick={() => availability(e)}>
          {e.is_available ? 'Available' : 'Unavailable'}</button></td>
        <td><div className="flex flex-wrap gap-1">{e.specializations ?
          e.specializations.split(',').map((tag,i) => <span className="tag" key={i}>{tag.trim()}</span>) : '—'}</div></td>
        <td><div className="flex flex-wrap gap-1">{tasks.filter(t => t.assigned_employee?.id === e.id && t.status !== 'completed')
          .map(t => <button className="chip" key={t.id} onClick={() => inspect(t.id)}><code>FM-{t.id}</code></button>)}</div></td>
        <td><code>{minutes(used)} / {capacity}m</code></td>
        <td><div className={near ? 'usage near' : 'usage'}>
          <div className="track"><div style={{ width: Math.min(100, percent ?? 0) + '%' }}/></div>
          <code>{percent === null ? '—' : percent + '%'}</code>
          {near && <span className="tag">Near capacity</span>}
        </div></td>
      </tr>
    })}
  </Table></section>
}

function summary(log) {
  let details
  try { details = JSON.parse(log.details) } catch { return log.details }
  if (!details || typeof details !== 'object') return log.details
  const transition = details.new_status && statuses[details.old_status] + ' → ' + statuses[details.new_status]
  return [details.task_id && 'FM-' + details.task_id, details.title, transition,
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
    <div className="toolbar"><Tabs options={['All', 'Tasks', 'Auth']} value={filter} change={change}/></div>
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
