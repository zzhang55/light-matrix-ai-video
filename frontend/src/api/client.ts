import type { LoginResponse, MeResponse } from './types'

const TOKEN_KEY = 'lm_token'

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly payload: Record<string, unknown> = {},
  ) {
    super(message)
  }
}

export function readToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function saveToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY)
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = readToken()
  const response = await fetch(path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  })
  const data = (await response.json().catch(() => ({}))) as Record<string, unknown> & { error?: string }
  if (!response.ok) {
    if (response.status === 401 && path !== '/api/auth/login') {
      clearToken()
      window.dispatchEvent(new Event('light-matrix:session-expired'))
    }
    throw new ApiError(data.error || '操作失败，请稍后重试', response.status, data)
  }
  return data as T
}

export function login(account: string, password: string) {
  return api<LoginResponse>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ account, password }),
  })
}

export function loadMe() {
  return api<MeResponse>('/api/me')
}
