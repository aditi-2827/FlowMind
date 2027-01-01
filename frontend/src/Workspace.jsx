import { minutes } from './lib/minutes'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, LayoutGroup, motion } from 'framer-motion'
import { Check, LoaderCircle, X, House } from 'lucide-react'
import { api } from './lib/api'
import { Audit, Tickets, Refresh, Team } from './Panels'
import { utcMillis } from './Deadline'
import Analytics from './Analytics'
import Inspector from './Inspector'

import { Summary, Personal, Planning, SprintForm, SprintSelect, SpaceSelect } from './Planning'

const glide = { duration: .14, ease: [.22, 1, .36, 1] }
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

function Intake({ submit, stage, close, spaces, sprints }) {
  const [fast, setFast] = useState(false)
  const [type, setType] = useState('task')
  const [space, setSpace] = useState('')
  const [sprint, setSprint] = useState('')
  const [category, setCategory] = useState('')
  return <>
    <PanelTitle close={close}>New task</PanelTitle>
    <div className="tabs mode mb-4">
      {['Add to Backlog','Fast-track & Auto-assign'].map((label,i) =>
        <button key={label} disabled={stage !== 'idle'} aria-pressed={fast === !!i} onClick={() => setFast(!!i)}>
          {fast === !!i && <motion.span className="slider" layoutId="intake" transition={glide}/>}
          <span className="tabName">{label}</span>
        </button>)}
    </div>
    <p className="mb-4">{fast ? 'Classify, estimate and route immediately into the active sprint.' : 'Classify and estimate now. Reserve workload when assigned.'}</p>
    <form className="grid gap-6" onSubmit={e => {
      e.preventDefault()
      const values = Object.fromEntries(new FormData(e.currentTarget))
      values.space_id = Number(space) || null
      if (!fast) values.sprint_id = Number(sprint) || null
      submit({ ...values, work_type: type }, fast)
    }}>
      <fieldset disabled={stage !== 'idle'} className="grid gap-5 min-w-0">
        <label>Title<input name="title" required minLength={3} placeholder="What needs to be done?"/></label>
        <label>Description<textarea name="description" required minLength={5} rows={3} placeholder="Describe the issue and expected outcome."/></label>
        <div className="grid gap-2">Work type
          <div className="facts">{['task','bug','feature','incident'].map(t =>
            <button key={t} type="button" className="pill capitalize" aria-pressed={type === t} onClick={() => setType(t)}>{t}</button>)}</div>
        </div>
        <div className="grid gap-3">
          <label>Category<input name="category" value={category} onChange={e => setCategory(e.target.value)}
            placeholder="Enter a category or choose below" autoComplete="off"/></label>
          <div className="flex flex-wrap gap-2">{categories.map(tag =>
            <button type="button" className="pill" key={tag} aria-pressed={category === tag}
              onClick={() => setCategory(tag === category ? '' : tag)}>{tag}</button>)}</div>
        </div>
        <SpaceSelect spaces={spaces} value={space} change={id => { setSpace(id); setSprint('') }} placeholder="Auto-match by category"/>
        {!fast && <SprintSelect sprints={sprints.filter(s => !space || !s.space_id || String(s.space_id) === space)}
          value={sprint} change={setSprint} placeholder="No sprint"/>}
      </fieldset>
      <motion.button className={'primary ' + stage} disabled={stage !== 'idle'} aria-live="polite"
        animate={{ width: stage === 'idle' ? 212 : 152 }} whileTap={{ scale: .98 }}>
        {stage === 'pending' ? <><LoaderCircle className="animate-spin"/>Saving…</> :
          stage === 'success' ? <><Check/>Task saved</> : fast ? 'Create & assign' : 'Add to Backlog'}
      </motion.button>
    </form>
  </>
}

function activeWork(task) {
  return ['assigned', 'in_progress', 'in_review'].includes(task.status)
}

function MyWorkload({ profile, tasks, availabilityPending, availabilityError, onToggle }) {
  const available = profile.is_available
  const used = profile.current_workload_minutes
  const capacity = profile.daily_capacity_minutes
  const percent = capacity > 0 ? used * 100 / capacity : 0
  const active = tasks.filter(activeWork).length
  const completed = tasks.filter(t => t.status === 'completed').length
  return <aside className="card personal grid gap-4">
    <h2>My workload</h2>
    <div className="grid gap-2">
      <div className="facts">
        <span className="flex items-center gap-2">
          <span aria-hidden="true" className={available ? 'dot live' : 'dot'}/>
          {available ? 'Available for new tasks' : 'Intake paused'}
        </span>
        <button className="quiet" disabled={availabilityPending} aria-busy={availabilityPending}
          onClick={() => onToggle(!available)}>
          {available ? 'Pause intake' : 'Resume intake'}
        </button>
      </div>
      {!available && <p>New auto-assignments skip you; current tasks and reviews stay unchanged.</p>}
      {availabilityError && <p role="alert">{availabilityError}</p>}
    </div>
    <div className="flex items-center flex-wrap gap-2">
      <span className="pill capitalize">{profile.skill_tier}</span>
      {profile.specializations.split(',').map(s => s.trim()).filter(Boolean).map(tag =>
        <span className="tag" key={tag}>{tag}</span>)}
    </div>
    <div className="flex items-center flex-wrap gap-2">
      <code>{minutes(used)} / {capacity}m</code>
      <code>{Math.round(percent)}%</code>
      {percent >= 80 && <span className="tag">Near capacity</span>}
    </div>
    <div className="measure"><div style={{ width: Math.min(percent, 100) + '%' }}/></div>
    <div className="flex gap-4"><span><code>{active}</code> active</span>
      <span><code>{completed}</code> completed</span></div>
  </aside>
}

export default function Workspace({ profile, setProfile, Navbar }) {
  const admin = profile.role === 'admin'
  const home = admin ? 'Summary' : 'For you'
  const board = admin ? 'Board' : 'My board'
  const list = admin ? 'List' : 'My list'
  const tabs = admin ? [home, 'Backlog & Sprints', board, list, 'Capacity', 'Analytics', 'Audit log']
    : [home, board, list, 'My workload']
  const all = admin ? 'All items' : 'My tasks'
  const [view, setView] = useState(home)
  const [scope, setScope] = useState('')
  const [filter, setFilter] = useState(all)
  const [assignee, setAssignee] = useState('')
  const [listSprint, setListSprint] = useState('')
  const [query, search] = useState('')
  const [selected, inspect] = useState(null)
  const [drawer, setDrawer] = useState(null)
  const [compact, setCompact] = useState(window.innerWidth < 1024)
  const [collapsed, setCollapsed] = useState(false)
  const [auditFilter, setAuditFilter] = useState('All')
  const [webhooks, setWebhooks] = useState({})
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState('')
  const [availabilityPending, setAvailabilityPending] = useState(false)
  const [claimingTaskId, setClaimingTaskId] = useState(null)
  const [claimError, setClaimError] = useState('')
  const [availabilityError, setAvailabilityError] = useState('')
  const profileRevision = useRef(0)
  const [refreshing, setRefreshing] = useState(false)
  const [connected, setConnected] = useState(true)
  const [threadRevision, setThreadRevision] = useState(0)
  const [data, setData] = useState(null)
  const [initial, setInitial] = useState(true)
  const [reportSprint, setReportSprint] = useState('')
  const [filteredReport, setFilteredReport] = useState(null)
  const [pendingReport, setPendingReport] = useState(false)
  const version = useRef(0)
  const requestId = useRef(0)
  const reportSelection = useRef(null)
  const loading = useRef(false)
  async function handleToggleMyAvailability(nextValue) {
    if (admin || availabilityPending) return
    setAvailabilityPending(true)
    setAvailabilityError('')
    try {
      const updated = await api.updateMyAvailability(nextValue)
      if (version.current === -1) return
      profileRevision.current++
      setProfile(updated)
    } catch (err) {
      setAvailabilityError('Could not update availability. ' + err.message)
    } finally {
      setAvailabilityPending(false)
    }
  }

  const refresh = useCallback(async ({ first = false, silent = false } = {}) => {
    if (silent && loading.current) return
    loading.current = true
    const id = ++version.current
    if (!silent) {
      setRefreshing(true)
      setError('')
    }
    try {
      if (!first) {
        const revision = profileRevision.current
        const current = await api.getMe()
        if (id !== version.current) return
        // A profile read started before a successful toggle may still have the old value.
        if (revision === profileRevision.current) setProfile(current)
        if (current.id !== profile.id || current.role !== profile.role) return
      }
      const reportErrors = {}
      async function loadReport(params = {}) {
        try { return await api.getAnalytics(params) }
        catch (err) {
          if (silent) throw err
          reportErrors[params.space_id || ''] = err.message
          return null
        }
      }
      const [tasks, spaces, sprints, inbox, employees, logs, report, queue] = await Promise.all([
        api.getTasks(), api.getSpaces(), api.getSprints(), api.getNotifications(),
        admin ? api.employees() : [], admin ? api.logs() : [], admin ? loadReport() : null,
        admin ? null : api.getAvailableTasks().then(availableTasks => ({ availableTasks }),
          err => ({ queueError: err.message })),
      ])
      if (id !== version.current) return
      // Preload space reports so scope changes never wait on a request.
      const reports = { '': report }
      const now = Date.now()
      setConnected(true)
      setData(old => ({ tasks, spaces, sprints, inbox, employees, logs, now,
        availableTasks: queue?.availableTasks ?? old?.availableTasks ?? [], queueError: queue?.queueError,
        reports: { ...old?.reports, '': report }, reportErrors: { ...reportErrors } }))
      setInitial(false)
      if (admin) {
        await Promise.all(spaces.map(async space => {
          reports[space.id] = await loadReport({ space_id: space.id })
        }))
        const selection = reportSelection.current
        if (selection) {
          const filtered = selection.sprintId
            ? await loadReport({ space_id: selection.spaceId, sprint_id: selection.sprintId })
            : reports[selection.spaceId]
          if (selection === reportSelection.current && id === version.current)
            setFilteredReport({ ...selection, report: filtered })
        }
      }
      if (id !== version.current) return
      setData(old => ({ ...old, reports, reportErrors }))
    } catch (err) {
      if (id === version.current) {
        setConnected(false)
        if (silent) return
        setError(err.message)
        // A ticket write may have succeeded even if another workspace endpoint failed.
        setThreadRevision(n => n + 1)
      }
    } finally {
      if (id === version.current) {
        setInitial(false)
        loading.current = false
        if (!silent) setRefreshing(false)
      }
    }
  }, [admin, profile.id, profile.role, setProfile])

  async function handleClaimTask(taskId) {
    if (admin || claimingTaskId != null || !profile.is_available) return
    setClaimingTaskId(taskId)
    setClaimError('')
    try {
      const claimed = await api.claimTask(taskId)
      if (version.current === -1) return
      setData(old => ({ ...old,
        availableTasks: old.availableTasks.filter(t => t.id !== taskId),
        tasks: [claimed, ...old.tasks.filter(t => t.id !== taskId)],
      }))
      await refresh()
    } catch (err) {
      setClaimError(err.message)
      if (err.status === 409 && version.current !== -1) {
        setData(old => ({ ...old, availableTasks: old.availableTasks.filter(t => t.id !== taskId) }))
        await refresh()
      }
    } finally {
      setClaimingTaskId(null)
    }
  }

  useEffect(() => {
    refresh({ first: true })
    return () => { version.current = -1 }
  }, [refresh])

  const lastSync = useRef(0)
  useEffect(() => {
    if (busy || initial) return
    let interval
    function sync() {
      const now = Date.now()
      if (document.visibilityState !== 'visible' || now - lastSync.current < 3000 || loading.current) return
      lastSync.current = now
      refresh({ silent: true })
    }
    function schedule() {
      clearInterval(interval)
      if (document.visibilityState === 'visible') interval = setInterval(sync, 15000)
    }
    function visibilityChanged() {
      schedule()
      sync()
    }
    schedule()
    window.addEventListener('focus', sync)
    document.addEventListener('visibilitychange', visibilityChanged)
    return () => {
      clearInterval(interval)
      window.removeEventListener('focus', sync)
      document.removeEventListener('visibilitychange', visibilityChanged)
    }
  }, [refresh, busy, initial])
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 3400)
    return () => clearTimeout(timer)
  }, [notice])
  useEffect(() => {
    const media = window.matchMedia('(max-width: 1023px)')
    const resize = () => {
      setCompact(media.matches)
      setDrawer(d => d === 'navigation' ? null : d)
    }
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  const toggleSidebar = useCallback(() => {
    if (compact) setDrawer(d => d === 'navigation' ? null : 'navigation')
    else setCollapsed(c => !c)
  }, [compact])
  useEffect(() => {
    function shortcut(e) {
      if (e.key === 'Escape' && selected && !drawer && !compact) inspect(null)
      if (e.repeat || e.ctrlKey || e.altKey || e.metaKey || e.target.isContentEditable ||
          e.target.closest('input,textarea,select')) return
      if (e.key === '[' && !selected && (!drawer || drawer === 'navigation')) toggleSidebar()
      if (e.key.toLowerCase() === 'c' && admin && !drawer && !selected) setDrawer('create')
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [drawer, selected, admin, toggleSidebar, compact])

  const { tasks = [], employees = [], spaces = [], sprints = [], logs = [], inbox = {count:0,items:[]}, now } = data || {}
  const space = spaces.find(s => String(s.id) === scope)
  const globalSprint = sprints.find(s => s.status === 'active')
  const open = sprints.filter(s => s.status !== 'completed')
  const relevant = open.filter(s => !scope || !s.space_id || s.space_id === space?.id)
  const active = relevant.find(s => s.status === 'active')
  const term = query.trim().toLowerCase()
  const matches = e => [e.full_name, e.username, e.skill_tier, e.specializations].join(' ').toLowerCase().includes(term)
  const employeeId = admin ? null : profile?.id
  const isMyAssigned = useCallback(task => employeeId != null &&
    (task.assigned_employee_id ?? task.assigned_employee?.id ?? null) === employeeId, [employeeId])
  const isMyReviewPending = useCallback(task => employeeId != null && !isMyAssigned(task) &&
    (task.reviewer_id ?? task.reviewer?.id ?? null) === employeeId && task.status === 'in_review',
  [employeeId, isMyAssigned])
  const owned = useMemo(() => tasks.filter(isMyAssigned), [tasks, isMyAssigned])
  const activeBySpace = useMemo(() => {
    const counts = new Map()
    for (const task of owned) {
      if (activeWork(task)) counts.set(task.space_id, (counts.get(task.space_id) ?? 0) + 1)
    }
    return counts
  }, [owned])
  const scoped = useMemo(() => tasks.filter(t => (!scope || String(t.space_id) === scope) &&
    [t.title, t.category, t.work_type, 'FM-' + t.id, t.assigned_employee?.full_name, t.assigned_employee?.username]
      .join(' ').toLowerCase().includes(term)), [tasks, scope, term])
  const queues = useMemo(() => {
    const work = admin ? scoped : scoped.filter(isMyAssigned)
    return {
      [all]: work,
      ...(!admin && { 'Needs my review': scoped.filter(isMyReviewPending) }),
      'In review': work.filter(t => t.status === 'in_review'),
      Blocked: work.filter(t => t.is_blocked),
      Overdue: work.filter(t => !['completed','backlog'].includes(t.status) && utcMillis(t.suggested_deadline_utc) < now),
      ...(admin && { Escalated: work.filter(t => t.status === 'unassigned') }),
    }
  }, [scoped, all, admin, now, isMyAssigned, isMyReviewPending])
  const attention = [...new Set(Object.values(queues).slice(1).flat())]
  const visible = queues[filter].filter(t => (!assignee || String(t.assigned_employee?.id) === assignee) &&
    (!listSprint || String(t.sprint_id) === listSprint) &&
    (view !== board || filter === 'Needs my review' ||
      (t.status !== 'backlog' && (globalSprint ? t.sprint_id === active?.id : !t.sprint_id))))
  const task = tasks.find(t => t.id === selected)
  const [threads, setThreads] = useState({})
  const threadId = task?.id
  const threadVersion = useRef(null)
  useEffect(() => {
    if (threadId == null) return
    const version = { id: threadId }
    threadVersion.current = version
    Promise.all([api.getTaskComments(threadId), api.getTaskActivity(threadId)])
      .then(([comments, activity]) => {
        if (version !== threadVersion.current) return
        setThreads(old => ({ ...old, [threadId]: { comments, activity } }))
        setData(old => ({ ...old, tasks: old.tasks.map(t =>
          t.id === threadId && t.comment_count !== comments.length ? { ...t, comment_count: comments.length } : t) }))
      }).catch(err => {
        if (version !== threadVersion.current) return
        setThreads(old => ({ ...old, [threadId]: {
          comments: [], activity: [], ...old[threadId], error: err.message,
        } }))
      })
    return () => { threadVersion.current = null }
  }, [threadId, now, threadRevision])

  async function mutate(id, key, action) {
    if (busy) return false
    setBusy(key)
    setError('')
    try {
      const result = await action()
      if (threadVersion.current?.id === id) threadVersion.current = null
      if (key === 'comment') {
        setThreads(old => {
          const cached = old[id]
          if (!cached || cached.comments.some(c => c.id === result.id)) return old
          return { ...old, [id]: { ...cached, comments: [...cached.comments, result] } }
        })
      }
      setData(old => ({ ...old, tasks: old.tasks.map(t => {
        if (t.id !== id) return t
        return key === 'comment' ? { ...t, comment_count: t.comment_count + 1 } : result
      }) }))
      if (key === 'approve') setNotice('FM-' + id + ' approved')
      await refresh()
      return true
    } finally {
      setBusy('')
    }
  }
  function taskAccess(task) {
    const isAssignee = isMyAssigned(task)
    const isReviewer = isMyReviewPending(task)
    const name = task.reviewer?.full_name
    const reviewLabel = isAssignee
      ? 'Awaiting peer review' + (name ? ' · ' + name : '')
      : 'In review · ' + (name || 'Unassigned reviewer')
    return { isAssignee, isReviewer, reviewLabel }
  }
  const ticket = { admin, taskAccess, spaces, inspect, busy, update, selected }
  const workload = !admin && <MyWorkload profile={profile} tasks={owned}
    {...{ availabilityPending, availabilityError }} onToggle={handleToggleMyAvailability}/>
  const stage = busy === 'create' ? 'pending' : busy === 'saved' ? 'success' : 'idle'

  function navigate(next) {
    setDrawer(null)
    inspect(null)
    setAssignee('')
    setListSprint('')
    if (filter !== 'Needs my review' || (next !== board && next !== list)) setFilter(all)
    setView(next)
  }
  function chooseSpace(value) {
    setScope(value)
    setFilter(all)
    setAssignee('')
    setListSprint('')
    setDrawer(null)
    requestId.current++
    reportSelection.current = null
    setPendingReport(false)
    setReportSprint('')
    setFilteredReport(null)
  }
  function close() {
    if (busy && drawer) return
    setDrawer(null)
    inspect(null)
  }
  async function run(key, action) {
    if (busy) return
    if (key === 'finish' || key.startsWith('start-')) setNotice('')
    setBusy(key)
    setError('')
    try {
      const result = await action()
      if (key === 'create') {
        setBusy('saved')
        setWebhooks(old => ({ ...old, [result.id]: result.n8n_triggered }))
        setData(old => ({ ...old, tasks:[result, ...(old?.tasks || [])] }))
        await new Promise(resolve => setTimeout(resolve, 380))
        setDrawer(null)
        inspect(result.id)
      }
      if (key === 'sprint') setDrawer(null)
      if (key.startsWith('start-')) {
        setNotice('Assigned ' + result.assigned_count + ' tasks · Escalated ' + result.escalated_count)
        setWebhooks(old => ({ ...old, ...Object.fromEntries(result.tasks.map(t => [t.id,t.n8n_triggered])) }))
      }
      if (key === 'finish') setNotice('Sprint completed · ' + result.rolled_over_count + ' rolled over')
      if (key.startsWith('task-') && result.status === 'completed') setNotice('FM-' + result.id + ' approved')
      await refresh()
    } catch (err) { setError(err.message) }
    finally { setBusy('') }
  }
  function update(id, status) {
    run('task-' + id, () => api.updateTaskStatus(id, status))
  }
  function filterAnalytics(spaceId, sprintId) {
    const id = ++requestId.current
    reportSelection.current = { spaceId, sprintId }
    setScope(spaceId)
    setReportSprint(sprintId)
    setError('')
    setPendingReport(true)
    api.getAnalytics({ space_id: spaceId, sprint_id: sprintId }).then(report => {
      if (id === requestId.current) setFilteredReport({ report, spaceId, sprintId })
    }).catch(err => {
      if (id === requestId.current) setError(err.message)
    }).finally(() => {
      if (id === requestId.current) setPendingReport(false)
    })
  }
  const sidebar = <aside className="scopeNav">
    <LayoutGroup id="sidebar-nav-group">
      <button className="homeLink" onClick={() => { chooseSpace(''); navigate(home); search('') }}>
        <House/>For you
      </button>
      <h2>Spaces</h2>
      {[{ id:'', name:'All operations' }, ...spaces].map(s =>
        <button key={s.id} aria-pressed={scope === String(s.id)} onClick={() => chooseSpace(String(s.id))}>
          {scope === String(s.id) && <motion.span layoutId="scope" className="scopePill" transition={glide}/>}
          <span>{s.key ? s.key + ' · ' : ''}{s.name}</span>
          {s.key && <code>{admin ? s.active_count : activeBySpace.get(s.id) ?? 0}</code>}
        </button>)}
      <h2>Filters</h2>
      {Object.entries(queues).map(([label, items]) =>
        <button key={label} aria-pressed={filter === label && (view === board || view === list)}
          onClick={() => { navigate(view === board ? board : list); setFilter(label) }}>
          <span>{label}</span><code>{items.length}</code>
        </button>)}
    </LayoutGroup>
  </aside>
  const modal = drawer || (compact && task)
  const inspector = task && <Inspector key={task.id} thread={threads[task.id]} webhook={webhooks[task.id]}
    {...{ task, spaces, sprints, employees, admin, taskAccess, busy, close, mutate }}/>
  const report = filteredReport?.spaceId === scope && filteredReport.sprintId === reportSprint
    ? filteredReport.report : reportSprint ? null : data?.reports?.[scope]
  return <>
    <Navbar user={profile} connected={connected} newTask={() => setDrawer('create')}
      expanded={compact ? drawer === 'navigation' : !collapsed} {...{ toggleSidebar, query, search, inbox, inspect }}/>
    {!compact && !collapsed && sidebar}
    <main className={'portal' + (compact || collapsed ? ' wide' : '') + (!compact && task ? ' docked' : '')}>
      <div className="viewHeader">
        <h1>{space ? space.key + ' · ' + space.name : 'All operations'}</h1>
        {active && <span className="pill">{active.name} · Active</span>}
        <Refresh {...{ refresh, refreshing }}/>
      </div>
      <LayoutGroup id="space-tabs">
        <div className="spaceTabs">{tabs.map(name => <button key={name} aria-current={name === view ? 'page' : undefined}
          onClick={() => navigate(name)}><span>{name}</span>
          {view === name && <motion.i layoutId="underline" transition={glide}/>}
        </button>)}</div>
      </LayoutGroup>
      {error && !modal && <p role="alert">{error}</p>}
      {notice && <div className="completion" role="status">{notice}</div>}
      {initial ? <div aria-label="Loading workspace" className="loading animate-pulse">
        {[1,2,3,4].map(i => <div key={i}/>)}</div> :
        <div className="content">
          {view === home && (admin
            ? <Summary tasks={scoped} {...{ active, now, attention, chooseSpace, scope }} {...ticket}/>
            : <Personal tasks={queues[all]} pending={queues['Needs my review']} {...ticket}
                availableTasks={data?.availableTasks ?? []} available={profile.is_available}
                claimingTaskId={claimingTaskId} claimError={claimError || data?.queueError}
                onClaim={handleClaimTask}>{workload}</Personal>)}
          {view === 'Backlog & Sprints' && <Planning sprints={relevant} tasks={scoped} active={globalSprint}
            now={now} create={() => setDrawer('sprint')} run={run} {...ticket}/>}
          {(view === board || view === list) && <section className="taskView">
            <div className="facts"><h2>{filter} <code>{visible.length}</code></h2>
              {listSprint && <button className="quiet" onClick={() => setListSprint('')}>
                {sprints.find(s => String(s.id) === listSprint)?.name}<X/></button>}
              {admin && <select aria-label="Assignee" value={assignee} onChange={e => setAssignee(e.target.value)}>
                <option value="">All assignees</option>
                {employees.map(e => <option key={e.id} value={e.id}>{e.full_name}</option>)}
              </select>}
            </div>
            <Tickets list={view === list} tasks={visible} filter={filter} {...ticket}/>
          </section>}
          {view === 'My workload' && workload}
          {view === 'Capacity' && <Team employees={employees.filter(matches)} tasks={scoped} {...{ busy, inspect }}
            availability={e => run('availability', () => api.updateEmployeeAvailability(e.id, !e.is_available))}/>}
          {view === 'Analytics' && <section className="reports">
            <div className="facts">
              <SpaceSelect spaces={spaces} value={scope} change={id => filterAnalytics(id, reportSprint)} placeholder="All spaces"/>
              <SprintSelect sprints={sprints} value={reportSprint} change={id => filterAnalytics(scope, id)} placeholder="All sprints"/>
              {pendingReport && <span role="status">Updating report…</span>}
            </div>
            {!report && !error && !data?.reportErrors?.[scope] && (refreshing || pendingReport)
              ? <p role="status">Loading report…</p>
              : <Analytics report={report} error={data?.reportErrors?.[scope]} matches={matches} openTeam={() => navigate('Capacity')}
              openEmployee={id => { navigate(list); search(''); setAssignee(String(id)); setListSprint(reportSprint) }}/>}
          </section>}
          {view === 'Audit log' && <section className="history"><Audit logs={logs.filter(log =>
            [log.actor, log.details, log.event_type].join(' ').toLowerCase().includes(term))}
            filter={auditFilter} change={setAuditFilter}/></section>}
        </div>}
    </main>
    {!compact && inspector && <aside key={task.id} className="ticketDock" aria-label="Ticket inspector">{inspector}</aside>}
    <AnimatePresence>{modal && <Drawer key={drawer || 'inspect'} kind={drawer === 'sprint' ? 'create' : drawer} close={close}>
      {error && drawer !== 'navigation' && <p role="alert">{error}</p>}
      {drawer === 'navigation' ? sidebar : drawer === 'create'
        ? <Intake {...{ stage, close, spaces }} sprints={open} submit={(values, fast) =>
          run('create', () => fast ? api.create(values) : api.createBacklogTask(values))}/>
        : drawer === 'sprint' ? <><PanelTitle close={close}>New sprint</PanelTitle>
          <SprintForm {...{ spaces, scope, busy }} submit={values => run('sprint', () => api.createSprint(values))}/></>
        : <>{notice && <p role="status" className="approvedNotice">{notice}</p>}{inspector}</>}
    </Drawer>}</AnimatePresence>
  </>
}
