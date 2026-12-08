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

// Backend en kötü durumda (LLM'e ulaşılamadığında) yaklaşık bir dakika içinde yedek yanıt döner.
const REQUEST_TIMEOUT_MS = 90_000

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = tokenStore.get()
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...init.headers,
      },
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'TimeoutError') {
      throw new ApiError(0, 'Yanıt çok uzun sürdü. Lütfen tekrar dene.')
    }
    throw new ApiError(0, 'Sunucuya ulaşılamadı. İnternet bağlantını ve uygulamanın çalıştığını kontrol et.')
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as FastApiError
    throw new ApiError(response.status, errorMessage(body, response.status))
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}
