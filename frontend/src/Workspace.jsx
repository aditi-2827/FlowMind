import { useCallback, useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowUpRight, Check, LoaderCircle, X, Menu, Columns3, List, Users, History } from 'lucide-react'
import { api } from './lib/api'
import { Actions, Audit, Badge, ExpandSearch, Tickets, Refresh, Team, statuses, timestamp } from './Panels'

const views = { Board: Columns3, List, 'Team capacity': Users, 'Audit log': History }
const categories = ['database', 'backend', 'frontend', 'ml', 'devops', 'qa', 'security', 'docs']

function Drawer({ close, children, kind }) {
  const dialog = useRef(null)
  useEffect(() => {
    const node = dialog.current
    node.showModal()
    return () => node.close()
  }, [])
  const offset = kind === 'create' ? { y: 16, opacity: 0 } : { x: kind ? '-100%' : '100%' }
  return <motion.dialog ref={dialog} aria-label={kind || 'Explainable assignment'} className={'drawer ' + (kind || '')}
    initial={offset} animate={{ x: 0, y: 0, opacity: 1 }} exit={offset}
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
          stage === 'success' ? <><Check/>Task saved</> : <>Create &amp; assign<ArrowUpRight/></>}
      </motion.button>
    </form>
  </>
}

function Assignment({ task, webhook, close, update, busy }) {
  const person = task.assigned_employee
  const allowed = task.status === 'assigned' ? ['in_progress', 'completed'] :
    task.status === 'in_progress' ? ['completed'] : []
  return <div>
    <PanelTitle close={close}><code>FM-{task.id}</code>
      <select aria-label="Task status" value={task.status} disabled={!!busy || !allowed.length}
        onChange={e => update(task.id, e.target.value)}>
        {Object.entries(statuses).map(([key, label]) =>
          <option key={key} value={key} disabled={!allowed.includes(key)}>{label}</option>)}
      </select>
    </PanelTitle>
    <div className="grid gap-4">
      <div><h3>{task.title}</h3><p className="mt-2">{task.description}</p></div>
      <h4>Explainable assignment engine</h4>
      <dl className="details">
        <dt>Classification</dt><dd><Badge label={task.predicted_tier}/> <code>{(task.classification_confidence * 100).toFixed(2)}%</code></dd>
        <dt>Estimated duration</dt><dd><code>{task.estimated_minutes.toFixed(2)} min</code></dd>
        <dt>Suggested deadline</dt><dd><code>{timestamp(task.suggested_deadline_utc)}</code></dd>
      </dl>
      <div className={person ? 'decision winner' : 'decision'}>
        <div className="flex items-center flex-wrap gap-2">
          <strong>{person ? person.full_name : 'Unassigned · Escalated'}</strong>
          {person && <span className="pill confirmed"><Check/>Assigned</span>}
        </div>
        {person && <p>{person.skill_tier} · <code>{person.current_workload_minutes} / {person.daily_capacity_minutes}m</code></p>}
        <p className="reason">{task.assignment_reason}</p>
      </div>
      <div className="flex items-center justify-between">n8n Webhook
        <span className={webhook ? 'pill confirmed' : 'pill'}>{webhook === undefined ? 'Not reported' : webhook ? 'Triggered' : 'Not triggered'}</span>
      </div>
      <Actions detailed {...{ task, busy, update }}/>
    </div>
  </div>
}

export default function Workspace({ user, Navbar }) {
  const [view, setView] = useState('Board')
  const [lastView, setLastView] = useState('Board')
  const [category, setCategory] = useState('')
  const [tier, setTier] = useState('')
  const [assignee, setAssignee] = useState('')
  const [filter, setFilter] = useState('All tasks')
  const [query, setQuery] = useState('')
  const [drawer, setDrawer] = useState(null)
  useEffect(() => {
    function shortcut(e) {
      if (drawer || e.repeat || e.ctrlKey || e.altKey || e.metaKey || e.target.isContentEditable ||
          e.target.closest('input,textarea,select,dialog')) return
      if (e.key.toLowerCase() === 'c') setDrawer('create')
      if (e.key === 'Escape') setSelected(null)
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [drawer])
  const [stage, setStage] = useState('idle')
  const [compact, setCompact] = useState(window.innerWidth < 1024)
  useEffect(() => {
    const media = window.matchMedia('(max-width: 1023px)')
    const resize = () => {
      setCompact(media.matches)
      setSelected(undefined)
      setDrawer(d => d === 'navigation' ? null : d)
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
  const [completed, setCompleted] = useState(null)
  useEffect(() => {
    if (!completed) return
    const timer = setTimeout(() => setCompleted(null), 1800)
    return () => clearTimeout(timer)
  }, [completed])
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
  function resetFilters(queue) {
    setFilter(queue)
    setCategory('')
    setTier('')
    setAssignee('')
    setQuery('')
  }
  function navigate(next) {
    setDrawer(null)
    setSelected(undefined)
    if (next === 'Board' || next === 'List') setLastView(next)
    setView(next)
    refresh(true)
  }
  async function submit(values) {
    if (stage !== 'idle') return
    setStage('pending')
    setError('')
    try {
      const task = await api.create(values)
      setWebhooks(previous => ({ ...previous, [task.id]: task.n8n_triggered }))
      setData(old => ({ ...old, tasks: [task, ...(old?.tasks || []).filter(t => t.id !== task.id)] }))
      setStage('success')
      refresh()
      await new Promise(resolve => setTimeout(resolve, 640))
      setSelected(task.id)
      resetFilters('All tasks')
      setView(lastView)
      setDrawer(null)
    } catch (err) { setError(err.message) }
    finally { setStage('idle') }
  }
  async function update(id, status) {
    setBusy({ id, status })
    try {
      const task = await api.update(id, status)
      if (status === 'completed') setCompleted(id)
      setData(old => ({ ...old, tasks: old.tasks.map(t => t.id === id ? task : t) }))
      await refresh()
    } catch (err) { setError(err.message) }
    finally { setBusy(null) }
  }
  const tasks = data?.tasks || []
  const employees = data?.employees || []
  const me = employees.find(e => e.username === user.username)
  const taskView = view === 'Board' || view === 'List'
  const dock = view === 'Board' && !compact
  const queues = {
    'All tasks': tasks,
    Critical: tasks.filter(t => t.predicted_tier === 'Critical'),
    Assigned: tasks.filter(t => t.status === 'assigned'),
    Escalated: tasks.filter(t => t.status === 'unassigned'),
    Completed: tasks.filter(t => t.status === 'completed'),
  }
  const visible = queues[filter].filter(t => {
    const person = t.assigned_employee
    return (!category || category === t.category) && (!tier || tier === t.predicted_tier)
      && (!assignee || assignee === String(person?.id ?? 'none'))
      && [t.title, t.category, person?.username, person?.full_name, 'FM-' + t.id]
        .join(' ').toLowerCase().includes(query.trim().toLowerCase())
  })
  const task = dock && selected === undefined ? visible[0] : tasks.find(t => t.id === selected)
  const modal = drawer || (!dock && task)
  function close() {
    if (drawer === 'create' && stage !== 'idle') return
    if (!drawer) setSelected(null)
    setDrawer(null)
  }
  const inspector = task && <Assignment task={task} webhook={webhooks[task.id]} {...{ close, update, busy }}/>
  const sidebar = <Navbar user={{ ...user, full_name: me?.full_name || user.username }}
    newTask={() => setDrawer('create')} stage={stage}>
    <div className="links">
      <h2>Workspace</h2>
      {Object.entries(views).map(([name, Icon]) =>
        <button key={name} aria-current={view === name ? 'page' : undefined} onClick={() => navigate(name)}>
          {view === name && <motion.span layoutId="sidebar-nav" className="slider"/>}
          <Icon/><span>{name}</span>
        </button>)}
      <h2>Queues</h2>
      {Object.entries(queues).map(([key, items]) =>
        <button key={key} aria-pressed={taskView && filter === key} onClick={() => {
          resetFilters(key)
          navigate(lastView)
        }}>{key}<code>{isInitialLoading ? '—' : items.length}</code></button>)}
    </div>
  </Navbar>
  const confirmation = completed && <div role="status" className="completion flex items-center gap-2">
    <Check/>FM-{completed} completed
  </div>
  const team = { employees, tasks, inspect: setSelected, loading: isInitialLoading }
  return <>
    {!compact && sidebar}
    <main className="portal">
      <div className="viewHeader">
        {compact && <button aria-label="Open navigation" onClick={() => setDrawer('navigation')}><Menu/></button>}
        <h1>{taskView ? 'Tasks' : view}</h1><span className="pill">Autonomous task routing</span>
        {taskView && <>
          <div className="filters">
            <select aria-label="Category" value={category} onChange={e => { setCategory(e.target.value); setSelected() }}>
              <option value="">All categories</option>
              {[...new Set(tasks.map(t => t.category).filter(Boolean))].sort().map(c => <option key={c}>{c}</option>)}
            </select>
            <select aria-label="Tier" value={tier} onChange={e => { setTier(e.target.value); setSelected() }}>
              <option value="">All tiers</option>
              {[...new Set(tasks.map(t => t.predicted_tier))].map(t => <option key={t}>{t}</option>)}
            </select>
            <select aria-label="Assignee" value={assignee} onChange={e => { setAssignee(e.target.value); setSelected() }}>
              <option value="">Assignee</option><option value="none">Unassigned</option>
              {employees.map(e => <option key={e.id} value={e.id}>{e.full_name}</option>)}
            </select>
          </div>
          <ExpandSearch query={query} change={q => { setQuery(q); setSelected() }}/>
        </>}
        <Refresh {...{ refresh, refreshing }}/>
      </div>
      {error && !modal && <p role="alert">{error}</p>}
      {isInitialLoading ? <div aria-label="Loading workspace" className="loading animate-pulse">
        {[1,2,3,4].map(i => <div key={i}/>)}</div> :
        <div className="content">
          {taskView && <Tickets list={view === 'List'} tasks={visible} selected={task?.id}
            inspect={setSelected} {...{ busy, update }}/>}
          {dock && inspector && <aside className="inspector">{inspector}</aside>}
          {view === 'List' && <Team compact {...team}/>}
          {view === 'Team capacity' && <Team {...team}/>}
          {view === 'Audit log' && <section className="history">
            <Audit logs={data?.logs || []} filter={auditFilter} change={setAuditFilter}/></section>}
        </div>}
      {!modal && confirmation}
    </main>
    <AnimatePresence>{modal && <Drawer key={drawer || 'inspect'} kind={drawer} close={close}>
      {error && drawer !== 'navigation' && <p role="alert">{error}</p>}
      {!drawer && confirmation}
      {drawer === 'navigation' ? sidebar : drawer === 'create' ? <Intake {...{ submit, stage, close }}/> : inspector}
    </Drawer>}</AnimatePresence>
  </>
}
