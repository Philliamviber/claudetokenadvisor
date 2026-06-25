// Thin fetch wrapper. All paths are relative so the backend can serve the SPA
// from the same origin in production; Vite proxies /api in dev.

async function request(path, options = {}) {
  let res
  try {
    res = await fetch(path, options)
  } catch (err) {
    throw new Error(`Network error: ${err.message}`)
  }
  if (!res.ok) {
    let detail = ''
    try {
      const body = await res.json()
      detail = body.detail ? ` — ${body.detail}` : ''
    } catch {
      // non-JSON error body; ignore
    }
    throw new Error(`HTTP ${res.status} ${res.statusText}${detail}`)
  }
  if (res.status === 204) return null
  return res.json()
}

export function get(path) {
  return request(path)
}

export function post(path, body) {
  return request(path, {
    method: 'POST',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
}

export function put(path, body) {
  return request(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

// Trigger a full import across all sources, then callers re-fetch.
export function importAll() {
  return post('/api/import?source=all')
}

export const api = {
  summary: () => get('/api/summary'),
  costTimeseries: () => get('/api/cost/timeseries'),
  usageTimeseries: () => get('/api/usage/timeseries'),
  byModel: () => get('/api/usage/by_model'),
  byProject: () => get('/api/usage/by_project'),
  sessions: (limit = 100) => get(`/api/sessions?limit=${limit}`),
  caps: () => get('/api/caps'),
  sources: () => get('/api/sources'),
  runs: (limit = 10) => get(`/api/runs?limit=${limit}`),
  getSettings: () => get('/api/settings'),
  putSettings: (body) => put('/api/settings', body),
}
