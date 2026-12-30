import { useCallback, useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowUpRight, Check, LoaderCircle, X } from 'lucide-react'
import { api } from './lib/api'
import { Actions, Audit, Badge, ExpandSearch, Queue, Refresh, Team, Tabs, statuses, timestamp } from './Panels'

const views = ['Tasks', 'Team capacity', 'Audit log']
const categories = ['database', 'backend', 'frontend', 'ml', 'devops', 'qa', 'security', 'docs']

function Drawer({ close, children }) {
  const dialog = useRef(null)
  useEffect(() => {
    const node = dialog.current
    node.showModal()
    return () => node.close()
  }, [])
  return <motion.dialog ref={dialog} aria-labelledby="drawer-title" className="drawer"
    initial={{ x: '100%' }} animate={{ x: 0 }} exit={{ x: '100%' }}
    onCancel={e => { e.preventDefault(); close() }}
    onClick={e => { if (e.target === dialog.current) close() }}>
    <div className="drawerBody">{children}</div>
  </motion.dialog>
}

function PanelTitle({ children, close }) {
  return <div className="panelTitle">
    <h2 id="drawer-title">{children}</h2>
    <button aria-label="Close panel" onClick={close}><X/></button>
  </div>
}

function Intake({ submit, stage, close }) {
  const [category, setCategory] = useState('')
  return <>
    <PanelTitle close={close}>New task</PanelTitle>
    <form className="grid gap-6" onSubmit={e => {
      e.preventDefault()
      submit(Object.fromEntries(new FormData(e.currentTarget)))
    }}>
      <fieldset disabled={stage !== 'idle'} className="grid gap-5 min-w-0">
        <label>Title<input name="title" required minLength={3} placeholder="What needs to be done?"/></label>
        <label>Description<textarea name="description" required minLength={5} rows={5} placeholder="Describe the issue and expected outcome."/></label>
        <div className="grid gap-3">
          <label>Category<input name="category" value={category} onChange={e => setCategory(e.target.value)}
            placeholder="Enter a category or choose below" autoComplete="off"/></label>
          <div className="flex flex-wrap gap-2">{categories.map(tag =>
            <button type="button" className="pill" key={tag} aria-pressed={category === tag}
              onClick={() => setCategory(tag === category ? '' : tag)}>{tag}</button>)}</div>
        </div>
      </fieldset>
      <motion.button className={'primary ' + stage} disabled={stage !== 'idle'} aria-live="polite"
        animate={{ width: stage === 'idle' ? 212 : 152 }} whileTap={{ scale: .98 }}>
        {stage === 'pending' ? <><LoaderCircle className="animate-spin"/>Assigning…</> :
          stage === 'success' ? <><Check/>Task saved</> : <>Create &amp; assign task<ArrowUpRight/></>}
      </motion.button>
    </form>
  </>
}

function Assignment({ task, webhook, close, update, busy, result }) {
  const person = task.assigned_employee
  return <motion.div initial={result ? { opacity: 0, x: 16 } : false} animate={{ opacity: 1, x: 0 }}>
    <PanelTitle close={close}>Explainable assignment <code>#{task.id}</code></PanelTitle>
    <div className="grid gap-5">
      <div><h3>{task.title}</h3><p className="mt-2">{task.description}</p></div>
      <dl className="details">
        <dt>Status</dt><dd><Badge label={statuses[task.status]}/></dd>
        <dt>Tier</dt><dd><Badge label={task.predicted_tier}/></dd>
        <dt>Confidence</dt><dd><code>{(task.classification_confidence * 100).toFixed(2)}%</code></dd>
        <dt>Estimate</dt><dd><code>{task.estimated_minutes} min</code></dd>
        <dt>Suggested deadline</dt><dd><code>{timestamp(task.suggested_deadline_utc)}</code></dd>
        <dt>n8n webhook</dt><dd>{webhook === undefined ? 'Not reported' : webhook ? 'Accepted' : 'Not triggered'}</dd>
      </dl>
      <div className={person ? 'decision winner' : 'decision'}>
        <div className="flex items-center flex-wrap gap-2">
          <strong>{person ? person.full_name : 'Unassigned · Escalated'}</strong>
          {person && <span className="pill confirmed"><Check/>Assigned</span>}
        </div>
        {person && <p>{person.skill_tier} · <code>{person.current_workload_minutes} / {person.daily_capacity_minutes}m</code></p>}
        <p className="reason">{task.assignment_reason}</p>
      </div>
      <Actions {...{ task, busy, update }}/>
      {result && <button className="quiet justify-self-start" onClick={close}>Done</button>}
    </div>
  </motion.div>
}

export default function Workspace({ user, Navbar }) {
  const [view, setView] = useState('Tasks')
  const [filter, setFilter] = useState('All')
  const [query, setQuery] = useState('')
  const [drawer, setDrawer] = useState(null)
  const dismissed = useRef(false)
  const [stage, setStage] = useState('idle')
  const [compact, setCompact] = useState(window.innerWidth < 1024)
  useEffect(() => {
    const media = window.matchMedia('(max-width: 1023px)')
    const resize = () => {
      setCompact(media.matches)
      if (media.matches) setSelected(undefined)
    }
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  const [data, setData] = useState(null)
  // undefined follows the newest visible task on desktop. null means explicitly closed.
  const [selected, setSelected] = useState()
  const [isInitialLoading, setInitialLoading] = useState(true)
  const [auditFilter, setAuditFilter] = useState('All')
  const [webhooks, setWebhooks] = useState({})
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(null)
  const [refreshing, setRefreshing] = useState(false)
  const version = useRef(0)
  const refresh = useCallback(async (quiet = false) => {
    const id = ++version.current
    setRefreshing(!quiet)
    setError('')
    try {
      const [tasks, employees, logs] = await Promise.all([api.tasks(), api.employees(), api.logs()])
      if (id === version.current) setData({ tasks, employees, logs })
    } catch (err) {
      if (id === version.current) setError('Could not refresh the workspace. ' + err.message)
    } finally {
      if (id === version.current) {
        setInitialLoading(false)
        setRefreshing(false)
      }
    }
  }, [])
  useEffect(() => { refresh() }, [refresh])
  function navigate(next) {
    if (next === view) return
    setView(next)
    refresh(true)
  }
  async function submit(values) {
    if (stage !== 'idle') return
    dismissed.current = false
    setStage('pending')
    setError('')
    try {
      const task = await api.create(values)
      setWebhooks(previous => ({ ...previous, [task.id]: task.n8n_triggered }))
      setData(old => ({ ...old, tasks: [task, ...(old?.tasks || []).filter(t => t.id !== task.id)] }))
      setStage('success')
      refresh()
      await new Promise(resolve => setTimeout(resolve, 640))
      if (dismissed.current) return
      setSelected(task.id)
      setFilter('All')
      setQuery('')
      setView('Tasks')
      setDrawer(current => current === 'create' ? 'result' : null)
    } catch (err) { setError(err.message) }
    finally { setStage('idle') }
  }
  async function update(id, status) {
    setBusy({ id, status })
    try {
      const task = await api.update(id, status)
      setData(old => ({ ...old, tasks: old.tasks.map(t => t.id === id ? task : t) }))
      await refresh()
    } catch (err) { setError(err.message) }
    finally { setBusy(null) }
  }
  const tasks = data?.tasks || []
  const visible = tasks.filter(t => {
    const person = t.assigned_employee
    const fields = [t.title, t.category, person?.username, person?.full_name]
    return (filter === 'All' || statuses[t.status] === filter) &&
      fields.join(' ').toLowerCase().includes(query.trim().toLowerCase())
  })
  const task = selected === undefined && !compact ? visible[0] : tasks.find(t => t.id === selected)
  const loading = isInitialLoading && !data
  const count = [tasks.length, data?.employees?.length, data?.logs?.length][views.indexOf(view)]
  const modal = drawer || (compact && view === 'Tasks' && task)
  function close() {
    if (drawer === 'create') dismissed.current = true
    if (drawer !== 'create') setSelected(null)
    setDrawer(null)
  }
  const inspector = task && <Assignment task={task} webhook={webhooks[task.id]}
    {...{ close, update, busy }} result={drawer === 'result'}/>
  const reload = <Refresh {...{ refresh, refreshing }}/>
  return <>
    <Navbar user={user} newTask={() => setDrawer('create')} stage={stage}>
      <Tabs navigation options={views} value={view} change={navigate}/>
    </Navbar>
    <main className="portal">
      <div className="viewHeader">
        <h1>{view}</h1><span className="pill"><code>{data ? count : '—'}</code>
          {view === 'Tasks' ? 'total' : view === 'Team capacity' ? 'employees' : 'recent events'}</span>
        {view !== 'Tasks' && reload}
      </div>
      {error && !modal && <p role="alert">{error}</p>}
      {view === 'Tasks' && <>
        <div className="toolbar">
          <Tabs options={['All','Assigned','In progress','Completed']} value={filter} change={setFilter}/>
          <div className="tools"><ExpandSearch query={query} change={setQuery}/>{reload}</div>
        </div>
        <div className="taskLayout">
          <Queue tasks={visible} filtered={tasks.length > 0} selected={task?.id} {...{ loading, busy, update }} inspect={setSelected}/>
          <AnimatePresence initial={false}>{!compact && inspector && !drawer &&
            <motion.aside className="card inspector" initial={{ x: 16, opacity: .85 }} animate={{ x: 0, opacity: 1 }}
              exit={{ opacity: 0 }} onKeyDown={e => { if (e.key === 'Escape') close() }}>
              {inspector}
            </motion.aside>}
          </AnimatePresence>
        </div>
      </>}
      {view === 'Team capacity' && <Team employees={data?.employees || []} loading={loading}/>}
      {view === 'Audit log' && <Audit logs={data?.logs || []} loading={loading} filter={auditFilter} change={setAuditFilter}/>}
    </main>
    <AnimatePresence>{modal && <Drawer close={close}>
      {error && <p role="alert">{error}</p>}
      {drawer === 'create' ? <Intake {...{ submit, stage, close }}/> : inspector}
    </Drawer>}</AnimatePresence>
  </>
}
