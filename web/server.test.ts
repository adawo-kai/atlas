import { expect, test } from 'vitest'
import { rewriteForwarded } from './server.mjs'

const seen = (headers: Record<string, string>, peer: string, trusted: string[] = []) => { rewriteForwarded(headers, peer, new Set(trusted)); return headers }

test('a visitor cannot choose the address that sign-in attempts are counted by', () => {
  expect(seen({ 'x-forwarded-for': '1.2.3.4', 'x-forwarded-host': 'evil.example', 'x-real-ip': '1.2.3.4' }, '::ffff:203.0.113.9')).toEqual({ 'x-forwarded-for': '203.0.113.9' })
  expect(seen({}, '203.0.113.9')).toEqual({ 'x-forwarded-for': '203.0.113.9' })
})

test('behind a named proxy only the address added by the proxy counts', () => {
  expect(seen({ 'x-forwarded-for': '1.2.3.4, 198.51.100.7' }, '10.0.0.2', ['10.0.0.2'])['x-forwarded-for']).toBe('198.51.100.7')
  expect(seen({}, '10.0.0.2', ['10.0.0.2'])['x-forwarded-for']).toBe('10.0.0.2')
})
