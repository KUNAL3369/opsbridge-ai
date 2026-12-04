const rawBaseUrl = import.meta.env.VITE_API_BASE_URL as string | undefined

export const API_BASE_URL =
  rawBaseUrl && rawBaseUrl.trim().length > 0
    ? rawBaseUrl.trim().replace(/\/+$/, '')
    : 'http://localhost:8000'

const MUTATING_METHODS = new Set(['POST', 'PATCH', 'PUT', 'DELETE'])

let activeWorkspaceIdRef: string | null = null
let onUnauthorizedRef: (() => void) | null = null

export function setApiWorkspaceId(workspaceId: string | null): void {
  activeWorkspaceIdRef = workspaceId
}

export function setOnUnauthorizedCallback(callback: (() => void) | null): void {
  onUnauthorizedRef = callback
}

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined' || !document.cookie) {
    return null
  }
  const prefix = `${encodeURIComponent(name)}=`
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim()
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length))
    }
    if (trimmed.startsWith(`${name}=`)) {
      return decodeURIComponent(trimmed.slice(name.length + 1))
    }
  }
  return null
}

export class ApiError extends Error {
  readonly status: number
  readonly details?: unknown

  constructor(status: number, message: string, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.details = details
  }
}

function extractErrorMessage(payload: unknown, fallback: string): string {
  if (payload && typeof payload === 'object' && 'detail' in payload) {
    const detail = (payload as { detail: unknown }).detail
    if (typeof detail === 'string' && detail.trim()) {
      return detail
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const messages = detail
        .map((entry) => {
          if (entry && typeof entry === 'object' && 'msg' in entry) {
            return String((entry as { msg: unknown }).msg)
          }
          return null
        })
        .filter((msg): msg is string => Boolean(msg))
      if (messages.length > 0) {
        return messages.join('; ')
      }
    }
  }
  return fallback
}

export async function requestJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const url = `${API_BASE_URL}${normalizedPath}`
  const method = (init.method ?? 'GET').toUpperCase()
  const headers = new Headers(init.headers)

  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  if (activeWorkspaceIdRef && !headers.has('X-Workspace-ID')) {
    headers.set('X-Workspace-ID', activeWorkspaceIdRef)
  }

  if (MUTATING_METHODS.has(method) && !headers.has('X-CSRF-Token')) {
    const csrfToken = readCookie('opsbridge_csrf')
    if (csrfToken) {
      headers.set('X-CSRF-Token', csrfToken)
    }
  }

  let response: Response
  try {
    response = await fetch(url, {
      ...init,
      credentials: init.credentials ?? 'include',
      headers,
    })
  } catch (error) {
    throw new ApiError(
      0,
      error instanceof Error
        ? `Network error: ${error.message}`
        : 'Unable to reach the backend API.',
    )
  }

  if (
    response.status === 401 &&
    onUnauthorizedRef &&
    normalizedPath !== '/api/auth/login' &&
    normalizedPath !== '/api/auth/me' &&
    normalizedPath !== '/api/auth/accept-invitation'
  ) {
    onUnauthorizedRef()
  }

  const contentType = response.headers.get('content-type') ?? ''
  const isJson = contentType.includes('application/json')
  const payload = isJson ? await response.json().catch(() => null) : null

  if (!response.ok) {
    const message = extractErrorMessage(
      payload,
      `Request failed with status ${response.status}`,
    )
    throw new ApiError(response.status, message, payload)
  }

  return payload as T
}
