// Backend ile konuşan tek yer. Giriş belirteci sekme kapanınca silinen sessionStorage'da tutulur.

const TOKEN_KEY = 'oz-yansitma-token'

export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type FastApiError = { detail?: string | { msg: string }[] }

function errorMessage(body: FastApiError, status: number): string {
  if (typeof body.detail === 'string') return body.detail
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    return body.detail.map((d) => d.msg.replace(/^Value error, /, '')).join(' ')
  }
  return `Beklenmeyen bir hata oluştu (HTTP ${status}).`
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = tokenStore.get()
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as FastApiError
    throw new ApiError(response.status, errorMessage(body, response.status))
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}
