import { minutes } from './lib/minutes'
import { useState } from 'react'
import { motion } from 'framer-motion'
import { Check, X } from 'lucide-react'
import { api } from './lib/api'
import { Deadline, timestamp } from './Deadline'
import { Badge, Initials, statuses } from './Panels'

const labels = {
  TASK_CLAIMED: 'Voluntarily claimed',
  REVIEWER_ASSIGNED: 'Peer reviewer assigned',
  TASK_CREATED_BACKLOG: 'Added to backlog', TASK_CLASSIFIED: 'Classified by ML',
  TASK_ASSIGNED: 'Assigned', TASK_ESCALATED: 'Escalated', TASK_STATUS_CHANGED: 'Status updated',
  TASK_BLOCKED: 'Blocker flagged', TASK_UNBLOCKED: 'Blocker cleared',
  TASK_REASSIGNED: 'Manually reassigned', TASK_COMMENT_ADDED: 'Comment added',
  SPRINT_STARTED: 'Sprint started', SPRINT_COMPLETED: 'Sprint completed',
}

function Activity({ entry }) {
  const key = entry.event_type
  const label = labels[key] ?? key.charAt(0).toUpperCase() + key.slice(1).toLowerCase().replaceAll('_', ' ')
  let details
  try { details = JSON.parse(entry.details) } catch { details = null }
  const transition = details?.old_status && details.new_status &&
    statuses[details.old_status] + ' → ' + statuses[details.new_status]
  const note = details?.note || details?.reason || details?.blocker_reason
  return <li>
    <strong>{label}</strong> · {entry.actor}
    <p><code>{timestamp(entry.timestamp)}</code></p>
    {transition && <p>{transition}</p>}
    {note && <p className="preserve">{note}</p>}
  </li>
}

function Collaboration({ task, thread, save, busy }) {
  const [activity, setActivity] = useState(false)
  const [body, setBody] = useState('')
  async function post(event) {
    event.preventDefault()
    if (!body.trim() || busy) return
    if (await save('comment', () => api.addTaskComment(task.id, body.trim()))) setBody('')
  }
  return <section className="collaboration">
    <div className="spaceTabs">
      {['Comments (' + task.comment_count + ')', 'Activity'].map((label, i) =>
        <button key={i} aria-current={activity === !!i ? 'page' : undefined} onClick={() => setActivity(!!i)}>
          <span>{label}</span>
          {activity === !!i && <motion.i layoutId="thread-tab" transition={{ duration:.14, ease:[.22,1,.36,1] }}/>}
        </button>)}
    </div>
    {thread?.error && <p role="alert">{thread.error}</p>}
    {!thread ? <p>Loading conversation…</p> : activity ?
      <ol className="timeline">
        {thread.activity.map(entry => <Activity key={entry.id} entry={entry}/>)}
        {!thread.activity.length && !thread.error && <li>No activity recorded yet.</li>}
      </ol> :
      <div className="comments">
        {thread.comments.map(c => <article key={c.id}>
          <Initials name={c.author_full_name}/>
          <div>
            <div className="facts"><strong>{c.author_full_name}</strong>
              <span className="pill capitalize">{c.author_role}</span></div>
            <p><code>{timestamp(c.created_at)}</code></p>
            <div className="preserve">{c.body}</div>
          </div>
        </article>)}
        {!thread.comments.length && !thread.error && <p>No comments yet.</p>}
      </div>}
    {!activity && <form onSubmit={post}>
      <textarea aria-label="Add comment" rows={3} placeholder="Add a progress update, review note, or handoff link..."
        value={body} disabled={busy === 'comment'} onChange={e => setBody(e.target.value)}
        onKeyDown={e => {
          if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !e.nativeEvent.isComposing) {
            e.preventDefault()
            e.currentTarget.form.requestSubmit()
          }
        }}/>
      <button className="quiet" disabled={!!busy || !body.trim()}>{busy === 'comment' ? 'Posting…' : 'Post comment'}</button>
    </form>}
  </section>
}

function employeeLabel(e) {
  const tier = e.skill_tier.charAt(0).toUpperCase() + e.skill_tier.slice(1)
  const used = e.current_workload_minutes
  const cap = e.daily_capacity_minutes
  const percent = cap > 0 ? Math.round(100 * used / cap) + '%' : '—'
  return e.full_name + ' · ' + tier + ' · ' + minutes(used) + ' / ' + cap + 'm (' + percent + ')'
}

function ActionForm({ kind, task, employees, submit, busy }) {
  const [text, setText] = useState('')
  const [owner, setOwner] = useState('')
  const [label, placeholder, button] = {
    revision: ['Review note (optional)', 'Explain what needs revision...', 'Send back to in progress'],
    blocker: ['Blocker reason', 'What is preventing progress?', 'Confirm blocker'],
    reassign: ['Override reason', 'Balancing sprint workload', 'Confirm reassignment'],
  }[kind]
  const override = kind === 'reassign'
  const options = override ? employees
    .filter(e => e.is_available && e.role !== 'admin' && e.id !== task.assigned_employee?.id)
    .map(e => {
      const free = e.daily_capacity_minutes * 100 - Math.round(e.current_workload_minutes * 100)
      return { e, free: free / 100, fits: free >= Math.round(task.estimated_minutes * 100) }
    }) : []
  const valid = (kind === 'revision' || !!text.trim()) &&
    (!override || options.some(({ e, fits }) => fits && String(e.id) === owner))
  return <form className="editBox" onSubmit={e => {
    e.preventDefault()
    if (valid) submit(text.trim() || undefined, Number(owner))
  }}>
    {override && <label>New assignee
      <select required value={owner} onChange={e => setOwner(e.target.value)}>
        <option value="">Select an available employee</option>
        {options.map(({ e, free, fits }) =>
          <option key={e.id} value={e.id} disabled={!fits}>
            {employeeLabel(e)} · {minutes(free)}m free{!fits && ' · Insufficient capacity'}
          </option>)}
      </select>
      {!options.some(o => o.fits) && <span role="status">
        No other available employee has the required {minutes(task.estimated_minutes)}m free.
      </span>}
    </label>}
    <label>{label}<textarea required={kind !== 'revision'} rows={2} value={text} placeholder={placeholder}
      onChange={e => setText(e.target.value)}/></label>
    <button className="quiet" disabled={!!busy || !valid}>{button}</button>
  </form>
}

function Workflow({ task, admin, taskAccess, employees, busy, save }) {
  const [form, setForm] = useState(null)
  const done = task.status === 'completed'
  const review = task.status === 'in_review'
  const { isAssignee, isReviewer, reviewLabel } = taskAccess(task)
  const canBlock = !done && (admin || isAssignee)
  const showForm = { revision: review && isReviewer, blocker: canBlock && !task.is_blocked, reassign: admin }[form]
  const toggle = kind => setForm(old => old === kind ? null : kind)
  const change = (status, note) => api.updateTaskStatus(task.id, status, note)
  const blocker = reason => api.updateTaskBlocker(task.id, { is_blocked: !!reason, blocker_reason: reason })
  async function apply(key, action) {
    if (await save(key, action)) setForm(null)
  }
  function submit(text, owner) {
    if (form === 'revision') return apply(form, () => change('in_progress', text))
    if (form === 'blocker') return apply(form, () => blocker(text))
    if (admin) return apply(form, () => api.reassignTask(task.id, { employee_id: owner, reason: text }))
  }
  return <>
    {task.is_blocked && <section className="blockerBanner">
      <strong>Blocked</strong><div className="preserve">{task.blocker_reason}</div>
      {canBlock && <button className="quiet" disabled={!!busy} onClick={() => apply('clear', () => blocker(null))}>Clear blocker</button>}
    </section>}
    <p className="preserve">{task.description}</p>
    {done ? <section className="doneStrip">
      <div>Actual duration <code>{task.actual_minutes == null ? '—' : task.actual_minutes.toFixed(2) + ' min'}</code></div>
      <div>Completed at <code>{timestamp(task.completed_at)}</code></div>
      <Deadline task={task}/>
    </section> : <>
      <div className="facts">
        {isAssignee && task.status === 'assigned' && <button className="quiet" disabled={!!busy}
          onClick={() => apply('start', () => change('in_progress'))}>Start work</button>}
        {isAssignee && task.status === 'in_progress' && <button className="quiet" disabled={!!busy}
          onClick={() => apply('submit', () => change('in_review'))}>Submit for review</button>}
        {review && (isReviewer ? <>
          <button className="primary" disabled={!!busy} onClick={() => apply('approve', () => change('completed'))}>
            Approve &amp; complete</button>
          <button className="quiet" disabled={!!busy} aria-expanded={form === 'revision'}
            onClick={() => toggle('revision')}>Request changes</button>
        </> : <span className="pill">{reviewLabel}</span>)}
        {canBlock && !task.is_blocked && <button className="quiet" disabled={!!busy} aria-expanded={form === 'blocker'}
          onClick={() => toggle('blocker')}>Flag blocker</button>}
        {admin && <button className="quiet" disabled={!!busy} aria-expanded={form === 'reassign'}
          onClick={() => toggle('reassign')}>Reassign</button>}
      </div>
      {showForm && <ActionForm key={form} kind={form} {...{ task, employees, busy, submit }}/>}
    </>}
  </>
}

function Metadata({ task, sprints, admin, save, busy }) {
  const [confirm, setConfirm] = useState(false)
  const sprint = sprints.find(s => s.id === task.sprint_id)
  const editable = admin && task.status !== 'completed'
  async function move(id) {
    if (await save('move', () => api.moveTaskSprint(task.id, id))) setConfirm(false)
  }
  return <>
    <dl className="details">
      <dt>Assignee</dt><dd>{task.assigned_employee?.full_name || 'Unassigned'}</dd>
      <dt>Peer reviewer</dt><dd>{task.reviewer
        ? <>{task.reviewer.full_name} · <span className="capitalize">{task.reviewer.skill_tier}</span></>
        : 'Not assigned'}</dd>
      <dt>Sprint</dt>
      <dd>{editable ? <select aria-label="Sprint" value={task.sprint_id ?? (task.assigned_employee ? 'none' : '')}
        disabled={!!busy} onChange={e => {
          const id = Number(e.target.value) || null
          if (!id && task.assigned_employee) setConfirm(true)
          else move(id)
        }}>
        {!sprint && task.assigned_employee && <option disabled value="none">No sprint</option>}
        <option value="">Backlog</option>
        {sprints.filter(s => ['active','planned'].includes(s.status) &&
          (!s.space_id || !task.space_id || s.space_id === task.space_id)).map(s =>
          <option key={s.id} value={s.id}>{s.name}</option>)}
      </select> : sprint?.name || 'No sprint'}</dd>
      <dt>Category</dt><dd>{task.category || '—'}</dd>
      {task.started_at && <><dt>Started</dt><dd><code>{timestamp(task.started_at)}</code></dd></>}
    </dl>
    {editable && confirm && <div className="editBox">
      <p>Moving to Backlog unassigns the owner and releases reserved workload.</p>
      <div className="facts">
        <button className="quiet" disabled={!!busy} onClick={() => setConfirm(false)}>Cancel</button>
        <button className="quiet" disabled={!!busy} onClick={() => move(null)}>Move to Backlog</button>
      </div>
    </div>}
  </>
}

function Assignment({ task, webhook }) {
  const person = task.assigned_employee
  const provenance = task.assignment_reason.startsWith('Manual override:') ? 'Manual override'
    : task.assignment_reason.startsWith('Voluntarily claimed') ? 'Voluntarily claimed'
    : 'Auto-assigned'
  return <section className="assignmentReadout">
    <h3>Explainable assignment engine</h3>
    <dl className="details">
      <dt>Classification</dt><dd><Badge label={task.predicted_tier}/> <code>{(task.classification_confidence * 100).toFixed(2)}%</code></dd>
      <dt>Estimated duration</dt><dd><code>{task.estimated_minutes.toFixed(2)} min</code></dd>
      <dt>Suggested deadline</dt><dd>{task.status !== 'completed' && <Deadline task={task}/>}</dd>
      <dd className="col-span-2"><code>{timestamp(task.suggested_deadline_utc)}</code></dd>
    </dl>
    <div className={person ? 'decision winner' : 'decision'}>
      <div className="facts">
        <strong>{person?.full_name || (task.status === 'backlog' ? 'Backlog · Awaiting assignment' : 'Escalated · Unassigned')}</strong>
        {person && <span className="pill confirmed"><Check/>{provenance}</span>}
      </div>
      {person && <p>{person.skill_tier} · <code>{minutes(person.current_workload_minutes)} / {person.daily_capacity_minutes}m</code></p>}
      <p className="reason preserve">{task.assignment_reason}</p>
    </div>
    <div className="facts">n8n Webhook
      <span className="pill">{webhook == null ? 'Not triggered' : webhook ? 'Triggered' : 'Not triggered'}</span>
    </div>
  </section>
}

export default function Inspector({ task, spaces, close, webhook, thread, mutate, ...props }) {
  const [failure, setFailure] = useState(null)
  const space = spaces.find(s => s.id === task.space_id)
  async function save(key, action) {
    setFailure(null)
    try {
      return await mutate(task.id, key, action)
    } catch (error) {
      setFailure({ key, message: error.message })
      return false
    }
  }
  const error = failure && <p role="alert">{failure.message}</p>
  return <div className="ticketInspector">
    <header>
      <div className="breadcrumb">
        <span>{space ? space.key + ' · ' + space.name : 'Unassigned space'} / <code>FM-{task.id}</code></span>
        <button aria-label="Close inspector" onClick={close}><X/></button>
      </div>
      <div className="facts"><span className="pill capitalize">{task.work_type}</span><Badge label={statuses[task.status]}/></div>
    </header>
    <h2>{task.title}</h2>
    <Workflow {...props} task={task} save={save}/>
    {failure?.key !== 'comment' && error}
    <Metadata {...props} task={task} save={save}/>
    <Assignment task={task} webhook={webhook}/>
    <Collaboration task={task} thread={thread} save={save} busy={props.busy}/>
    {failure?.key === 'comment' && error}
  </div>
}
