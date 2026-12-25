export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: Record<string, unknown> = {}) {
    super(message)
  }
}

interface Options { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal }

async function send(path: string, { method, body, form, signal }: Options): Promise<Response> {
  const headers: Record<string, string> = { 'X-Atlas-Request': '1', 'x-atlas-locale': document.documentElement.lang || 'en' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, { method: method ?? (body !== undefined || form ? 'POST' : 'GET'), headers, body: form ?? (body !== undefined ? JSON.stringify(body) : undefined), signal, credentials: 'same-origin' })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ApiError(0, 'offline', 'The server cannot be reached')
  }
  if (response.ok) return response
  const error = (await response.json().catch(() => null))?.error
  throw new ApiError(response.status, error?.code ?? (response.status >= 500 ? 'internal_error' : 'unknown'), error?.message ?? response.statusText, error?.details ?? {})
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const response = await send(path, options)
  return (response.status === 204 ? undefined : await response.json()) as T
}

/** Download through fetch, so that a failure is shown in the page and not as raw JSON in a new tab. */
export async function download(path: string, fallback: string): Promise<void> {
  const response = await send(path, {})
  const name = /filename="?([^";]+)/.exec(response.headers.get('content-disposition') ?? '')?.[1] ?? fallback
  const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(await response.blob()), download: name })
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
}

export const query = (params: Record<string, string | number | null | undefined>) => {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
  const s = q.toString()
  return s ? `?${s}` : ''
}
