import { minutes } from './lib/minutes'
import { useState } from 'react'
import { motion } from 'framer-motion'
import { LoaderCircle, Plus } from 'lucide-react'
import { api } from './lib/api'
import { Badge, Ticket, statuses } from './Panels'
import { timestamp, utcMillis } from './Deadline'

export function SpaceSelect({ spaces, value, change, placeholder }) {
  return <select aria-label="Space" name="space_id" value={value} onChange={e => change(e.target.value)}>
    <option value="">{placeholder}</option>
    {spaces.map(s => <option key={s.id} value={s.id}>{s.key} · {s.name}</option>)}
  </select>
}

export function SprintSelect({ sprints, value, change, placeholder, disabled }) {
  return <select aria-label={placeholder} name="sprint_id" disabled={disabled} value={value ?? ''}
    onChange={e => change(e.target.value)}>
    <option value="">{placeholder}</option>
    {sprints.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
  </select>
}

export function SprintForm({ spaces, scope, submit, busy }) {
  const [space, setSpace] = useState(scope)
  return <form className="grid gap-4" onSubmit={e => {
    e.preventDefault()
    const values = Object.fromEntries(new FormData(e.currentTarget))
    for (const key of ['start_date', 'end_date']) values[key] = values[key] ? values[key] + 'T00:00:00Z' : null
    submit({ ...values, space_id: Number(space) || null })
  }}>
    <label>Name<input required name="name"/></label>
    <label>Goal<textarea name="goal" rows={2}/></label>
    <SpaceSelect spaces={spaces} value={space} change={setSpace} placeholder="All spaces"/>
    <label>Start date (UTC)<input type="date" name="start_date"/></label>
    <label>End date (UTC)<input type="date" name="end_date"/></label>
    <button className="primary" disabled={!!busy}>{busy ? 'Saving…' : 'Create sprint'}</button>
  </form>
}

function SprintInfo({ sprint, tasks, now }) {
  const count = tasks.length
  const done = tasks.filter(t => t.status === 'completed').length
  const days = Math.ceil((utcMillis(sprint.end_date) - now) / 86400000)
  return <div className="sprintInfo">
    <h2>{sprint.name}<span className="pill capitalize">{sprint.status}</span></h2>
    {sprint.goal && <p>{sprint.goal}</p>}
    <div className="facts">
      <code>{timestamp(sprint.start_date).slice(0,10)} – {timestamp(sprint.end_date).slice(0,10)} UTC</code>
      {Number.isFinite(days) && <span>{days < 0 ? 'Window ended' : days + ' days remaining'}</span>}
      <span><code>{done} / {count}</code> completed</span>
      <code>{minutes(tasks.reduce((sum,t) => sum + t.estimated_minutes, 0))} min</code>
    </div>
    <div className="measure"><div style={{ width: (count ? 100 * done / count : 0) + '%' }}/></div>
  </div>
}

export function Summary({ active, tasks, now, attention, chooseSpace, scope, ...ticket }) {
  return <div className="brief">
    <section className="card">{active
      ? <SprintInfo sprint={active} tasks={tasks.filter(t => t.sprint_id === active.id)} now={now}/>
      : <p>No active sprint in this space.</p>}</section>
    <div className="briefGrid">
      <section className="card">
        <h2>Status breakdown</h2>
        {['backlog','assigned','in_progress','in_review','completed','blocked'].map(key =>
          <div className="statusLine" key={key}><span>{statuses[key] || 'Blocked'}</span>
            <code>{tasks.filter(t => key === 'blocked' ? t.is_blocked : t.status === key).length}</code></div>)}
      </section>
      <section className="card"><h2>Needs attention</h2>
        {!attention.length && <p>No items need attention.</p>}
        {attention.map(t => <Ticket key={t.id} task={t} {...ticket}>
          <span className="pill">{t.status === 'in_review' ? ticket.taskAccess(t).reviewLabel : statuses[t.status]}</span>
        </Ticket>)}
      </section>
    </div>
    <h2>Spaces</h2>
    <div className="spacesGrid">{ticket.spaces.map(s => <button key={s.id} className="card"
      aria-pressed={scope === String(s.id)} onClick={() => chooseSpace(String(s.id))}>
      <code>{s.key}</code><strong>{s.name}</strong>
      <span>{s.active_count} active · {s.in_review_count} in review</span>
      <span>{s.backlog_count} backlog · {s.blocked_count} blocked</span>
    </button>)}</div>
  </div>
}

function OpenQueue({ tasks, spaces, available, claimingTaskId, claimError, onClaim }) {
  return <section className="card">
    <h2>Available to claim <code>{tasks.length}</code></h2>
    {claimError && <p role="alert">{claimError}</p>}
    {!tasks.length && !claimError && <p>No unassigned tasks waiting to be claimed.</p>}
    {!available && tasks.length > 0 && <p>Resume intake to claim</p>}
    {tasks.map(task => {
      const space = spaces.find(s => s.id === task.space_id)
      return <article key={task.id} className="facts claimRow">
        <code>FM-{task.id}</code>
        <span className="tag capitalize">{task.work_type}</span>
        {space && <code>{space.key}</code>}
        <strong className="subject">{task.title}</strong>
        <Badge label={task.predicted_tier}/>
        <code>{minutes(task.estimated_minutes)}m</code>
        {task.domain_match && <span className="flex items-center gap-2">
          <i aria-hidden="true" className="dot live"/>Domain match
        </span>}
        <span className="pill">{task.has_capacity ? 'Fits capacity' : 'Insufficient capacity'}</span>
        <button className="quiet" disabled={claimingTaskId != null || !available || !task.has_capacity}
          onClick={() => onClaim(task.id)}>
          {claimingTaskId === task.id ? 'Claiming...' : 'Claim task'}
        </button>
      </article>
    })}
  </section>
}

export function Personal({ tasks, pending, availableTasks, available, claimingTaskId, claimError, onClaim,
  children, ...ticket }) {
  const ranks = { Critical: 0, Moderate: 1, Basic: 2 }
  const active = tasks.filter(t => ['assigned','in_progress'].includes(t.status))
    .sort((a,b) => ranks[a.predicted_tier] - ranks[b.predicted_tier] || utcMillis(a.suggested_deadline_utc) - utcMillis(b.suggested_deadline_utc))
  const review = tasks.filter(t => t.status === 'in_review')
  return <div className="brief">{children}
    {[[active,'Assigned to me'],[review,'Waiting peer review'],[pending,'Needs my review']].map(([rows,title]) =>
      <section className="card" key={title}><h2>{title} <code>{rows.length}</code></h2>
        {!rows.length && <p>{rows === pending ? 'No reviews pending.' : 'No tasks here.'}</p>}
        {rows.map(t => <Ticket key={t.id} task={t} {...ticket}/>)}
      </section>)}
    <OpenQueue tasks={availableTasks} spaces={ticket.spaces} {...{ available, claimingTaskId, claimError, onClaim }}/>
  </div>
}

export function Planning({ sprints, tasks, now, active, create, run, ...ticket }) {
  const [confirm, setConfirm] = useState(null)
  const backlog = tasks.filter(t => t.sprint_id == null || t.status === 'backlog')
  const move = t => <SprintSelect value={t.sprint_id} disabled={!!ticket.busy}
    sprints={sprints.filter(s => !s.space_id || !t.space_id || t.space_id === s.space_id)}
    placeholder={t.sprint_id ? 'Return to backlog' : 'Assign to sprint'}
    change={id => run('move', () => api.moveTaskSprint(t.id, Number(id) || null))}/>
  return <div className="brief">
    <div className="facts"><h2>Active &amp; planned sprints</h2>
      <button className="quiet" onClick={create}><Plus/>New sprint</button></div>
    {!sprints.length && <p>No open sprints.</p>}
    {sprints.map(s => {
      const rows = tasks.filter(t => t.sprint_id === s.id)
      const starting = ticket.busy === 'start-' + s.id
      return <section className="card" key={s.id}>
        <SprintInfo sprint={s} tasks={rows} now={now}/>
        {rows.map(t => <Ticket key={t.id} task={t} {...ticket}>
          <span className="pill">{t.status === 'in_review' ? ticket.taskAccess(t).reviewLabel : statuses[t.status]}</span>
          {t.status !== 'completed' && <span onClick={e => e.stopPropagation()}>{move(t)}</span>}
        </Ticket>)}
        {s.status === 'planned' ?
          <span title={active ? 'Complete the active sprint first' : undefined}>
            <motion.button className="quiet" animate={{ width: starting ? 104 : 132 }}
              disabled={!!ticket.busy || !!active} onClick={() => run('start-' + s.id, () => api.startSprint(s.id))}>
              {starting ? <><LoaderCircle className="animate-spin"/>Starting</> : 'Start sprint'}
            </motion.button>
          </span> :
          <div className="relative">
            <button className="quiet" disabled={!!ticket.busy} onClick={() => setConfirm(confirm ? null : s.id)}>Complete sprint</button>
            {confirm === s.id && <motion.div className="card confirmSprint" initial={{ scale:.97 }} animate={{ scale:1 }}>
              <p>Unfinished tasks will return to Backlog and release their reserved workload.</p>
              <div className="facts"><button className="quiet" onClick={() => setConfirm(null)}>Cancel</button>
                <button className="quiet" disabled={!!ticket.busy} onClick={() => {
                  setConfirm(null)
                  run('finish', () => api.completeSprint(s.id))
                }}>Confirm completion</button></div>
            </motion.div>}
          </div>}
      </section>
    })}
    <section className="card"><h2>Backlog <code>{backlog.length}</code></h2>
      {!backlog.length && <p>No backlog tasks.</p>}
      {backlog.map(t => <Ticket key={t.id} task={t} {...ticket}>
        <code>{(t.classification_confidence * 100).toFixed(1)}% confidence</code>
        <span onClick={e => e.stopPropagation()}>{move(t)}</span>
      </Ticket>)}
    </section>
  </div>
}
