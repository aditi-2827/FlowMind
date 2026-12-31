import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, LayoutGroup, motion } from 'framer-motion'
import { ArrowUpRight, Check, LoaderCircle, X, Menu, Columns3, List, Users, History, ChartNoAxesColumn } from 'lucide-react'
import { api } from './lib/api'
import { Actions, Audit, Badge, ExpandSearch, Tickets, Refresh, Team, statuses } from './Panels'
import { Deadline, timestamp } from './Deadline'
import Analytics from './Analytics'

const views = { Board: Columns3, List, 'Team capacity': Users, Analytics: ChartNoAxesColumn, 'Audit log': History }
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
    <p className="mb-4">FlowMind classifies priority, estimates duration, and assigns the best-fit teammate automatically.</p>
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
        {task.status === 'completed' && <>
          <dt>Actual duration</dt><dd><code>{task.actual_minutes == null ? '—' : task.actual_minutes.toFixed(2) + ' min'}</code></dd>
        </>}
        <dt>Suggested deadline</dt><dd><Deadline task={task}/></dd>
        <dd className="col-span-2"><code>{timestamp(task.suggested_deadline_utc)}</code></dd>
        {task.started_at && <><dt>Started</dt><dd><code>{timestamp(task.started_at)}</code></dd></>}
        {task.completed_at && <><dt>Completed</dt><dd><code>{timestamp(task.completed_at)}</code></dd></>}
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

function MyWorkload({ profile, tasks }) {
  const used = profile.current_workload_minutes
  const capacity = profile.daily_capacity_minutes
  const percent = capacity > 0 ? used * 100 / capacity : 0
  const active = tasks.filter(t => ['assigned', 'in_progress'].includes(t.status)).length
  const completed = tasks.filter(t => t.status === 'completed').length
  return <aside className="card personal grid gap-4">
    <h2>My workload</h2>
    <div className="flex items-center flex-wrap gap-2">
      <span className="pill capitalize">{profile.skill_tier}</span>
      {profile.specializations.split(',').map(s => s.trim()).filter(Boolean).map(tag =>
        <span className="tag" key={tag}>{tag}</span>)}
    </div>
    <div className="flex items-center flex-wrap gap-2">
      <code>{used} / {capacity}m</code>
      <code>{Math.round(percent)}%</code>
      {percent >= 80 && <span className="tag">Near capacity</span>}
    </div>
    <div className="measure"><div style={{ width: Math.min(percent, 100) + '%' }}/></div>
    <div className="flex gap-4"><span><code>{active}</code> active</span>
      <span><code>{completed}</code> completed</span></div>
  </aside>
}

export default function Workspace({ profile, setProfile, Navbar }) {
  const isAdmin = profile?.role === 'admin'
  const allTasks = isAdmin ? 'All tasks' : 'My tasks'
  const navigation = isAdmin ? views : { Board: Columns3, List }
  const [view, setView] = useState('Board')
  const [lastView, setLastView] = useState('Board')
  const [category, setCategory] = useState('')
  const [tier, setTier] = useState('')
  const [assignee, setAssignee] = useState('')
  const [filter, setFilter] = useState(allTasks)
  const [query, setQuery] = useState('')
  const [drawer, setDrawer] = useState(null)
  useEffect(() => {
    function shortcut(e) {
      if (drawer || e.repeat || e.ctrlKey || e.altKey || e.metaKey || e.target.isContentEditable ||
          e.target.closest('input,textarea,select,dialog')) return
      if (isAdmin && e.key.toLowerCase() === 'c') setDrawer('create')
      if (e.key === 'Escape') setSelected(null)
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [drawer, isAdmin])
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
  const [connected, setConnected] = useState(true)
  const refresh = useCallback(async (initial = false) => {
    if (version.current === null) return
    const id = ++version.current
    setRefreshing(true)
    setError('')
    try {
      if (!initial) {
        const current = await api.getMe()
        if (id !== version.current) return
        setProfile(current)
        // A role change remounts the workspace with an empty, correctly scoped cache.
        if (current.id !== profile.id || current.role !== profile.role) return
      }
      const [tasks, employees, logs, report] = await Promise.all([
        api.tasks(), isAdmin ? api.employees() : [], isAdmin ? api.logs() : [],
        isAdmin ? api.getAnalytics().then(analytics => ({ analytics }), err => ({ error: err.message })) : {},
      ])
      if (id === version.current) {
        setConnected(true)
        setData(old => ({ tasks, employees, logs, analytics: report.analytics ?? old?.analytics,
          analyticsError: report.error }))
      }
    } catch (err) {
      if (id === version.current) {
        setConnected(false)
        setError('Could not refresh the workspace. ' + err.message)
      }
    } finally {
      if (id === version.current) {
        setInitialLoading(false)
        setRefreshing(false)
      }
    }
  }, [isAdmin, profile.id, profile.role, setProfile])
  useEffect(() => {
    version.current = 0
    refresh(true)
    return () => { version.current = null }
  }, [refresh])
  function resetFilters(queue) {
    setFilter(queue)
    setCategory('')
    setTier('')
    setAssignee('')
    setQuery('')
  }
  function navigate(next) {
    if (!isAdmin && next !== 'Board' && next !== 'List') next = 'Board'
    setDrawer(null)
    setSelected(undefined)
    if (next === 'Board' || next === 'List') setLastView(next)
    setView(next)
  }
  async function submit(values) {
    if (!isAdmin || stage !== 'idle') return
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
  const tasks = useMemo(() => data?.tasks ?? [], [data?.tasks])
  const employees = data?.employees || []
  const taskView = view === 'Board' || view === 'List'
  const dock = view === 'Board' && !compact
  const queues = useMemo(() => ({
    [allTasks]: tasks,
    Critical: tasks.filter(t => t.predicted_tier === 'Critical'),
    Assigned: tasks.filter(t => t.status === 'assigned'),
    [isAdmin ? 'Escalated' : 'In progress']: tasks.filter(t => t.status === (isAdmin ? 'unassigned' : 'in_progress')),
    Completed: tasks.filter(t => t.status === 'completed'),
  }), [tasks, allTasks, isAdmin])
  const visible = useMemo(() => queues[filter].filter(t => {
    const person = t.assigned_employee
    return (!category || category === t.category) && (!tier || tier === t.predicted_tier)
      && (!assignee || assignee === String(person?.id ?? 'none'))
      && [t.title, t.category, person?.username, person?.full_name, 'FM-' + t.id]
        .join(' ').toLowerCase().includes(query.trim().toLowerCase())
  }), [queues, filter, category, tier, assignee, query])
  const task = dock && selected === undefined ? visible[0] : tasks.find(t => t.id === selected)
  const modal = drawer || (!dock && task)
  function close() {
    if (drawer === 'create' && stage !== 'idle') return
    if (!drawer) setSelected(null)
    setDrawer(null)
  }
  const inspector = task && <Assignment task={task} webhook={webhooks[task.id]} {...{ close, update, busy }}/>
  const sidebar = <Navbar user={profile} connected={connected}
    newTask={() => setDrawer('create')} stage={stage}>
    <LayoutGroup id="sidebar-nav-group">
    <div className="links">
      <h2>Workspace</h2>
      {Object.entries(navigation).map(([name, Icon]) =>
        <button key={name} aria-current={view === name ? 'page' : undefined} onClick={() => navigate(name)}>
          {view === name && <motion.span layoutId="sidebar-nav" aria-hidden="true"
            className="slider absolute inset-0 z-0 pointer-events-none"
            transition={{ duration: 0.14, ease: [0.22, 1, 0.36, 1] }}/>}
          <span className="navLabel"><Icon/>{isAdmin ? name : 'My ' + name.toLowerCase()}</span>
        </button>)}
      <h2>Queues</h2>
      {Object.entries(queues).map(([key, items]) =>
        <button key={key} aria-pressed={taskView && filter === key} onClick={() => {
          resetFilters(key)
          navigate(lastView)
        }}><span className="navLabel">{key}</span><code>{isInitialLoading ? '—' : items.length}</code></button>)}
    </div>
    </LayoutGroup>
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
        <h1>{taskView ? filter : view}</h1><span className="pill">Autonomous task routing</span>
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
            {isAdmin && <select aria-label="Assignee" value={assignee} onChange={e => { setAssignee(e.target.value); setSelected() }}>
              <option value="">Assignee</option><option value="none">Unassigned</option>
              {employees.map(e => <option key={e.id} value={e.id}>{e.full_name}</option>)}
            </select>}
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
          {view === 'List' && (isAdmin ? <Team compact {...team}/> : <MyWorkload profile={profile} tasks={tasks}/>)}
          {view === 'Team capacity' && <Team {...team}/>}
          {view === 'Analytics' && <Analytics report={data?.analytics} error={data?.analyticsError}
            openEmployee={id => {
              resetFilters(allTasks)
              setAssignee(String(id))
              navigate('List')
            }}
            openTeam={() => navigate('Team capacity')}/>}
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
