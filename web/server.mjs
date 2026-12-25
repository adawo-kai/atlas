/* The production server: `next start` plus one rule.
   Next.js passes X-Forwarded-For on exactly as the visitor sent it, and the API counts sign-in attempts by that address,
   so a visitor could invent a new address for every attempt. Here the header is always written from the real connection.
   Behind an HTTPS proxy, name its address in ATLAS_WEB_TRUSTED_PROXIES: then the last address, the one it added, is used. */
import { createServer } from 'node:http'
import { pathToFileURL } from 'node:url'

const plain = (address) => (address ?? '').trim().replace(/^::ffff:/i, '')

export function rewriteForwarded(headers, peer, trusted) {
  const from = plain(peer)
  if (trusted.has(from)) {
    const last = plain(String(headers['x-forwarded-for'] ?? '').split(',').at(-1))
    headers['x-forwarded-for'] = last || from
    return
  }
  for (const h of ['forwarded', 'x-forwarded-host', 'x-forwarded-proto', 'x-forwarded-port', 'x-real-ip']) delete headers[h]
  headers['x-forwarded-for'] = from
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.env.NODE_ENV = 'production'
  const { default: next } = await import('next')
  const hostname = process.env.ATLAS_WEB_HOST ?? '127.0.0.1', port = Number(process.env.ATLAS_WEB_PORT ?? 3010)
  const trusted = new Set((process.env.ATLAS_WEB_TRUSTED_PROXIES ?? '').split(',').map(plain).filter(Boolean))
  const app = next({ dev: false, hostname, port, dir: import.meta.dirname })
  const handle = app.getRequestHandler()
  await app.prepare()
  createServer((req, res) => {
    rewriteForwarded(req.headers, req.socket.remoteAddress, trusted)
    void handle(req, res)
  }).listen(port, hostname, () => console.log(`ATLAS web: http://${hostname}:${port}`))
}
