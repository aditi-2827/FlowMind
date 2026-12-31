const base = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '')
const key = 'flowmind.session'

export function session() {
  try {
    const value = JSON.parse(localStorage.getItem(key))
    return value?.token && value.username ? value : null
  } catch {
    return null
  }
}

export function signOut() {
  localStorage.removeItem(key)
  window.dispatchEvent(new Event('flowmind-session'))
}

async function request(path, { method = 'GET', body, publicRoute = false, signal } = {}) {
  const headers = {}
  const token = session()?.token
  if (!publicRoute) headers.Authorization = 'Bearer ' + token
  if (body && !(body instanceof URLSearchParams)) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(body)
  }
  let response
  try {
    response = await fetch(base + path, { headers, method, body, signal })
  } catch {
    throw new Error('Cannot reach FlowMind. Check the API connection and try again.')
  }
  if (response.status === 401 && !publicRoute && session()?.token === token) signOut()
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    if (response.status === 403) throw new Error(typeof detail === 'string' ? detail : 'Permission denied.')
    if (Array.isArray(detail)) throw new Error(detail.map(e => e.loc.at(-1) + ': ' + e.msg).join('. '))
    throw new Error(typeof detail === 'string' ? detail : 'Request failed (HTTP ' + response.status + ')')
  }
  if (!data) throw new Error('The API returned an unexpected response.')
  return data
}

export const api = {
  health: () => request('/', { publicRoute: true, signal: AbortSignal.timeout(5000) }),
  signup: body => request('/auth/signup', { method: 'POST', publicRoute: true, body }),
  async login(username, password) {
    const body = new URLSearchParams({ username, password })
    const data = await request('/auth/login', { method: 'POST', publicRoute: true, body })
    if (!data.access_token) throw new Error('Missing access token.')
    localStorage.setItem(key, JSON.stringify({ username, token: data.access_token }))
    window.dispatchEvent(new Event('flowmind-session'))
  },
  tasks: () => request('/tasks'),
  getMe: () => request('/auth/me'),
  getAnalytics: () => request('/analytics'),
  employees: () => request('/employees'),
  logs: () => request('/audit-logs?limit=50'),
  create: body => request('/tasks/create-and-assign', { method: 'POST', body }),
  update: (id, status) => request('/tasks/' + id + '/status', { method: 'PATCH', body: { status } }),
}
