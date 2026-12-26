import type { NextConfig } from 'next'
import createNextIntlPlugin from 'next-intl/plugin'

const api = process.env.ATLAS_API_URL ?? 'http://127.0.0.1:8010'

const config: NextConfig = {
  distDir: process.env.ATLAS_WEB_DIST ?? '.next', // a second build can be tried while the first one is serving
  poweredByHeader: false,
  reactStrictMode: true,
  // The browser talks to one origin. The API is never open to other sites, so it needs no CORS.
  rewrites: async () => [{ source: '/api/v1/:path*', destination: `${api}/api/v1/:path*` }],
  // Two build workers are enough for this number of pages and leave memory for the rest of the computer.
  experimental: { proxyTimeout: 120_000, cpus: 2 },
  headers: async () => [
    {
      source: '/((?!api/).*)',
      headers: [
        { key: 'X-Content-Type-Options', value: 'nosniff' },
        { key: 'X-Frame-Options', value: 'DENY' },
        { key: 'Referrer-Policy', value: 'same-origin' },
        { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(), payment=()' },
        { key: 'Cross-Origin-Opener-Policy', value: 'same-origin' },
      ],
    },
  ],
}

export default createNextIntlPlugin('./src/i18n/request.ts')(config)
