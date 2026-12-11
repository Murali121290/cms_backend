import axios from 'axios'

const api = axios.create({
  baseURL: '/api/v2',
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true, // enables cookie-based auth for cms_backend
})

// ── Request: strip baseURL for /api/v1 endpoints ────────────────────────────────
api.interceptors.request.use(
  (config) => {
    if (config.url?.startsWith('/api/v1')) {
      config.baseURL = ''
    }
    return config
  },
  (error) => Promise.reject(error)
)

// ── Response: on 401 try to refresh the session, then retry ─────────────────────
//
// The prior behaviour (unconditional ``window.location.replace('/login')``)
// manifested as "page exits unexpectedly" during long-running flows: the
// user runs a 100+ second Save, the 1-hour JWT expires mid-flight, the NEXT
// request (e.g. the GET ``/files/{id}/xhtml`` triggered by Review Findings)
// returns 401, and the interceptor hard-replaces the page before the editor
// can render — no error, no Cancel, just gone.
//
// Fix: try POST ``/session/refresh`` once on the first 401. If the refresh
// succeeds the fresh cookie is already on the response and we retry the
// original request transparently. Only when the refresh itself fails do we
// fall through to the login redirect. One in-flight refresh is shared by
// all parallel 401s via a module-level promise so a burst of requests
// refreshes once, not N times.
let _refreshInFlight: Promise<boolean> | null = null

async function _tryRefresh(): Promise<boolean> {
  if (_refreshInFlight) return _refreshInFlight
  _refreshInFlight = (async () => {
    try {
      // Explicit raw axios call — cannot use ``api`` here, we are inside
      // its own interceptor and recursing would not loop but we want the
      // refresh call to bypass the retry logic entirely.
      await axios.post(
        '/api/v2/session/refresh',
        {},
        { withCredentials: true },
      )
      return true
    } catch {
      return false
    } finally {
      _refreshInFlight = null
    }
  })()
  return _refreshInFlight
}

api.interceptors.response.use(
  (res) => res,
  async (error) => {
    const original = error.config
    if (
      error.response?.status === 401
      && original
      && !original._retriedAfterRefresh
      // The refresh endpoint itself returning 401 must not retry — that
      // just means the user is really logged out.
      && !(original.url || '').includes('/session/refresh')
      // Login / session bootstrap failures must still surface as 401 so
      // the login screen can render the right error.
      && !(original.url || '').includes('/session/login')
    ) {
      const refreshed = await _tryRefresh()
      if (refreshed) {
        original._retriedAfterRefresh = true
        return api(original)
      }
    }
    if (error.response?.status === 401) {
      if (window.location.pathname !== '/login') {
        window.location.replace('/login')
      }
    }
    return Promise.reject(error)
  }
)

export const getApiErrorMessage = (error: unknown, fallback?: string): string => {
  if (axios.isAxiosError(error) && error.response?.data) {
    const data = error.response.data as any
    if (typeof data === 'object' && data !== null) {
      if ('message' in data && typeof data.message === 'string') return data.message
      if ('detail' in data) {
        const detail = data.detail
        if (typeof detail === 'string') return detail
        if (Array.isArray(detail)) {
          // Format FastAPI validation error array: [{type, loc, msg, input}, ...]
          return detail
            .map((err: any) => {
              if (err && typeof err === 'object') {
                const locStr = Array.isArray(err.loc) ? err.loc.join('.') : (err.loc || '')
                return `${locStr ? locStr + ': ' : ''}${err.msg || err.message || JSON.stringify(err)}`
              }
              return String(err)
            })
            .join(', ')
        }
        if (typeof detail === 'object' && detail !== null) {
          if ('message' in detail && typeof detail.message === 'string') return detail.message
          if ('msg' in detail && typeof detail.msg === 'string') return detail.msg
          return JSON.stringify(detail)
        }
      }
      if ('error' in data && typeof data.error === 'string') return data.error
      return JSON.stringify(data)
    }
  }
  if (fallback) return fallback
  return error instanceof Error ? error.message : 'An error occurred'
}

export const apiClient = api
export default api
