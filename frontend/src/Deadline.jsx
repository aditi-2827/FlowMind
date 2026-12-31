import { useSyncExternalStore } from 'react'

const listeners = new Set()
let now = Date.now()
let interval

function snapshot() {
  return now
}

function subscribe(listener) {
  listeners.add(listener)
  if (listeners.size === 1) {
    now = Date.now()
    interval = setInterval(() => {
      now = Date.now()
      listeners.forEach(notify => notify())
    }, 1000)
  }
  return () => {
    listeners.delete(listener)
    if (!listeners.size) clearInterval(interval)
  }
}

export function utcMillis(value) {
  if (!value) return NaN
  return Date.parse(/(Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : value + 'Z')
}

export function timestamp(value) {
  const time = utcMillis(value)
  return Number.isFinite(time) ? new Date(time).toISOString().slice(0, 19).replace('T', ' ') + ' UTC' : '—'
}

function countdown(ms) {
  const seconds = ms > 0 ? Math.ceil(ms / 1000) : Math.floor(-ms / 1000)
  const minutes = Math.floor(seconds / 60)
  const hours = Math.floor(minutes / 60)
  const duration = hours >= 24 ? `${Math.floor(hours / 24)}d ${hours % 24}h`
    : hours ? `${hours}h ${minutes % 60}m` : `${minutes}m ${seconds % 60}s`
  return ms > 0 ? duration + ' left' : 'Overdue ' + duration
}

function Countdown({ deadline }) {
  const remaining = deadline - useSyncExternalStore(subscribe, snapshot)
  return <code className={'pill deadline' + (remaining <= 0 ? ' overdue' : '')}>{countdown(remaining)}</code>
}

export function Delivery({ timely }) {
  return <span className="pill deadline">{timely && <i className="dot live"/>}
    {timely ? 'On time' : 'Completed late'}</span>
}

export function Deadline({ task }) {
  const deadline = utcMillis(task.suggested_deadline_utc)
  if (!Number.isFinite(deadline)) return null
  if (task.status !== 'completed') return <Countdown deadline={deadline}/>
  const completed = utcMillis(task.completed_at)
  return Number.isFinite(completed) ? <Delivery timely={completed <= deadline}/> : null
}
