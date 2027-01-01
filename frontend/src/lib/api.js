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
    const error = new Error(typeof detail === 'string' ? detail : 'Request failed (HTTP ' + response.status + ')')
    error.status = response.status
    throw error
  }
  if (!data) throw new Error('The API returned an unexpected response.')
  return data
}

function filtered(path, params = {}) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value != null && value !== '') query.set(key, value)
  }
  return request(query.size ? path + '?' + query : path)
}

const post = (path, body) => request(path, { method: 'POST', body })
const patch = (path, body) => request(path, { method: 'PATCH', body })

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
  getTasks: params => filtered('/tasks', params),
  getAvailableTasks: () => request('/tasks/available'),
  claimTask: taskId => post('/tasks/' + taskId + '/claim'),
  getSpaces: () => request('/spaces'),
  getSprints: () => request('/sprints'),
  createSprint: body => post('/sprints', body),
  startSprint: id => post('/sprints/' + id + '/start'),
  completeSprint: id => post('/sprints/' + id + '/complete'),
  createBacklogTask: body => post('/tasks/backlog', body),
  moveTaskSprint: (id, sprintId) => patch('/tasks/' + id + '/sprint', { sprint_id: sprintId }),
  updateTaskBlocker: (id, body) => patch('/tasks/' + id + '/blocker', body),
  reassignTask: (id, body) => patch('/tasks/' + id + '/reassign', body),
  updateEmployeeAvailability: (id, isAvailable) => patch('/employees/' + id + '/availability', { is_available: isAvailable }),
  getTaskComments: id => request('/tasks/' + id + '/comments'),
  addTaskComment: (id, body) => post('/tasks/' + id + '/comments', { body }),
  getTaskActivity: id => request('/tasks/' + id + '/activity'),
  getNotifications: () => request('/notifications'),
  getMe: () => request('/auth/me'),
  updateMyAvailability: isAvailable => patch('/auth/me/availability', { is_available: Boolean(isAvailable) }),
  getAnalytics: params => filtered('/analytics', params),
  employees: () => request('/employees'),
  logs: () => request('/audit-logs?limit=50'),
  create: body => request('/tasks/create-and-assign', { method: 'POST', body }),
  updateTaskStatus: (id, status, note) => patch('/tasks/' + id + '/status', { status, note }),
}
