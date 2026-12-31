import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { AnimatePresence, motion, MotionConfig } from 'framer-motion'
import { ArrowRight, ChevronDown, Eye, EyeOff, LogOut, Moon, Plus, Sun } from 'lucide-react'
import { api, session, signOut } from './lib/api'
import { Initials } from './Panels'
import Workspace from './Workspace'
import '@fontsource/ibm-plex-sans/latin-400.css'
import '@fontsource/ibm-plex-sans/latin-500.css'
import '@fontsource/ibm-plex-sans/latin-600.css'
import '@fontsource/ibm-plex-mono/latin-400.css'
import './style.css'

function Navbar({ user, children, newTask, stage, connected }) {
  const [dark, setDark] = useState(document.documentElement.dataset.theme === 'dark')
  const [publicHealth, setHealth] = useState(null)
  const health = user ? connected : publicHealth
  const [open, setOpen] = useState(false)
  const menu = useRef(null)
  const trigger = useRef(null)
  useEffect(() => {
    if (user) return
    const check = () => api.health().then(data => setHealth(data.status === 'FlowMind Backend Active'))
      .catch(() => setHealth(false))
    check()
    const timer = setInterval(check, 30000)
    return () => clearInterval(timer)
  }, [user])
  useEffect(() => {
    function outside(e) {
      if (!menu.current?.contains(e.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [])
  function toggle() {
    const theme = dark ? 'light' : 'dark'
    document.documentElement.dataset.theme = theme
    localStorage.setItem('flowmind.theme', theme)
    setDark(!dark)
  }
  const healthLabel = health === null ? 'Checking API' : health ? 'API online' : 'API offline'
  return <header className={user ? "navbar shell" : "navbar"}>
    <nav className={user ? 'flex items-center gap-4' : 'wrap flex items-center gap-4'}>
      <div className="brand flex items-center gap-2">
        <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="3.5">
          {[0, 7, 14].map(y => <path key={y} transform={'translate(0 '+y+')'} d="M1 12 H7 C15 12 15 4 23 4 H31"/>)}
        </svg><span>FlowMind</span>
      </div>
      <span className="health pill" role="status" aria-label={healthLabel} title={healthLabel}>
        <i className={health ? 'dot live' : 'dot'}/><span>{healthLabel}</span>
      </span>
      {user?.role === 'admin' && <button className="primary newTask" disabled={stage !== 'idle'} onClick={newTask}>
        <Plus/>Create task<kbd>C</kbd></button>}
      {children}
      <motion.button className="pill theme ml-auto" aria-label="Toggle dark mode" aria-pressed={dark}
        whileTap={{ scaleX: 1.08, scaleY: .88 }} onClick={toggle}>
        {dark ? <Sun/> : <Moon/>}<span>{dark ? 'Light' : 'Dark'}</span>
      </motion.button>
      {user && <div className="relative account" ref={menu} onBlur={e => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false)
      }} onKeyDown={e => { if (e.key === 'Escape') { setOpen(false); trigger.current.focus() } }}>
        <button className="user" aria-label={user.username} ref={trigger} onClick={() => setOpen(!open)} aria-expanded={open}>
          <Initials name={user.full_name}/>
          <span className="identity"><span className="truncate">{user.full_name}</span>
            <span className="pill">{user.role === 'admin' ? 'Admin' : 'Employee'}</span>
          </span><ChevronDown/>
        </button>
        <AnimatePresence>{open && <motion.div className="menu card"
          style={{ transformOrigin: `${(trigger.current?.offsetWidth || 0) / 2}px calc(100% + 8px)` }}
          initial={{ opacity: 0, scale: .93, y: -8 }} animate={{ opacity: 1, scale: 1, y: 0 }}
          exit={{ opacity: 0, scale: .95, y: -8 }}>
          <button onClick={() => { setOpen(false); signOut() }}><LogOut/>Sign out</button>
        </motion.div>}</AnimatePresence>
      </div>}

    </nav>
  </header>
}

function FlowArt() {
  return <svg className="art" viewBox="0 0 560 520" fill="none" aria-hidden="true" preserveAspectRatio="xMidYMid slice">
    <defs><pattern id="dots" width="20" height="20" patternUnits="userSpaceOnUse">
      <circle cx="10" cy="10" r="1" fill="currentColor" opacity=".22"/>
    </pattern></defs>
    <rect width="560" height="520" fill="url(#dots)"/>
    {Array.from({ length: 36 }, (_, i) => <path key={i} stroke="currentColor" strokeWidth="1.2"
      d={`M-20 ${224+i*6} C145 ${224+i*6} 98 ${66+i*10} 216 ${66+i*10} S328 ${320-i*4} 408 ${320-i*4} S488 ${134+i*7} 590 ${134+i*7}`}/>)}
  </svg>
}

function Login() {
  const [signup, setSignup] = useState(false)
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(e) {
    e.preventDefault()
    const data = Object.fromEntries(new FormData(e.currentTarget))
    data.username = data.username.trim()
    setBusy(true)
    setError('')
    try {
      if (signup) {
        await api.signup({ ...data, full_name: data.full_name.trim() })
        setSignup(false)
      }
      await api.login(data.username, data.password)
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <main className="auth wrap">
    <section className="card authCard">
      <form onSubmit={submit} className="grid gap-4">
        <div><span className="pill">Employee portal</span>
          <h1>{signup ? 'Create account' : 'Sign in'}</h1>
          <p>{signup ? 'Set up your employee profile.' : 'Access your tasks and team workload.'}</p>
        </div>
        {signup && <label>Full name<input required pattern={String.raw`.*\S.*`} name="full_name" autoComplete="name"/></label>}
        <label>Username<input name="username" required pattern={String.raw`.*\S.*`} autoComplete="username" placeholder="Your username"/></label>
        <label>Password
          <span className="relative"><input required type={visible ? 'text' : 'password'} name="password"
            autoComplete={signup ? 'new-password' : 'current-password'} placeholder="Your password"/>
            <button type="button" className="reveal" aria-label={visible ? 'Hide password' : 'Show password'}
              onClick={() => setVisible(!visible)}>{visible ? <EyeOff/> : <Eye/>}</button>
          </span>
        </label>
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? 'Please wait…' : signup ? 'Create account' : 'Sign in'}<ArrowRight/></button>
        <p className="text-sm">{signup ? 'Already registered?' : 'New to FlowMind?'}{' '}
          <button type="button" className="link" disabled={busy} onClick={() => {
            setSignup(!signup); setVisible(false); setError('')
          }}>{signup ? 'Sign in' : 'Create account'}</button>
        </p>
      </form>
      <FlowArt/>
    </section>
  </main>
}

function SignedIn() {
  const [profile, setProfile] = useState(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    api.getMe().then(value => {
      if (active) setProfile(value)
    }).catch(err => {
      if (active) setError(err.message)
    })
    return () => { active = false }
  }, [attempt])
  if (error) return <div className="flex flex-wrap items-center gap-3 p-6">
    <p role="alert">{error}</p>
    <button className="quiet" onClick={() => { setError(''); setAttempt(n => n + 1) }}>Retry</button>
    <button className="quiet" onClick={signOut}>Sign out</button>
  </div>
  if (!profile) return <div role="status" className="p-6">Loading profile…</div>
  return <Workspace key={profile.id + ':' + profile.role} profile={profile} setProfile={setProfile} Navbar={Navbar}/>
}

function App() {
  const [user, setUser] = useState(session)
  useEffect(() => {
    const sync = () => setUser(session())
    window.addEventListener('flowmind-session', sync)
    window.addEventListener('storage', sync)
    return () => {
      window.removeEventListener('flowmind-session', sync)
      window.removeEventListener('storage', sync)
    }
  }, [])
  return <MotionConfig reducedMotion="user" transition={{ duration: .28, ease: [.22, 1, .36, 1] }}>
    {user ? <SignedIn key={user.token}/> : <><Navbar/><Login/></>}
  </MotionConfig>
}

createRoot(document.getElementById('root')).render(<App/>)
