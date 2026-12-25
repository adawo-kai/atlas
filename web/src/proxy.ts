import { NextResponse, type NextRequest } from 'next/server'

const dev = process.env.NODE_ENV === 'development'

/** A fresh nonce per page: only scripts of this build can run. Map hosts are listed because a person may choose an outside base map. */
export function proxy(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID())
  const maps = 'https://tiles.openfreemap.org https://tile.openstreetmap.org'
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ''}`,
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob: ${maps}`,
    `connect-src 'self' ${maps}`,
    "worker-src 'self' blob:",
    "font-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join('; ')
  const headers = new Headers(request.headers)
  headers.set('x-nonce', nonce)
  headers.set('Content-Security-Policy', csp)
  const response = NextResponse.next({ request: { headers } })
  response.headers.set('Content-Security-Policy', csp)
  return response
}

export const config = { matcher: ['/((?!api/|_next/static|_next/image|.*\\.(?:svg|png|ico|json|bin)$).*)'] }
