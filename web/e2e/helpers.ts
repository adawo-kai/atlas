import { expect, type APIRequestContext, type Page } from '@playwright/test'
import { randomBytes } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { STRINGS } from '../src/i18n/strings'

export const STATE = '../.local/e2e-state.json'
export const CITY = '../.local/e2e-city.json'
/** The city that start.setup.ts made for this run. */
export const city = (): { ws: string; org: string; person: Person } => JSON.parse(readFileSync(CITY, 'utf-8'))
export const open = (page: Page, path: string) => page.goto(`/w/${city().ws}/${path}`)

/** The English text of the interface by its key, so that a changed wording does not break the tests. */
export function say(key: string) {
  if (!STRINGS[key]) throw new Error(`no text ${key}`)
  return STRINGS[key][0]
}

export const headers = (page: Page) => ({ 'X-Atlas-Request': '1', Origin: new URL(page.url()).origin })
export const newcomer = () => ({ name: 'Test Person', email: `e2e-${randomBytes(6).toString('hex')}@example.com`, password: randomBytes(12).toString('base64url') })
export type Person = ReturnType<typeof newcomer>

export async function register(page: Page, p: Person) {
  await page.goto('/register')
  await page.getByLabel(say('auth.name'), { exact: true }).fill(p.name)
  await page.getByLabel(say('auth.email')).fill(p.email)
  await page.getByLabel(say('auth.password')).fill(p.password)
  await page.getByRole('button', { name: say('auth.register') }).click()
  await page.waitForURL('**/start*', { timeout: 20_000 })
}

/** Everything a page must not do: crash, print errors, fail a request. A 401 only means that nobody is signed in yet. */
export function watch(page: Page) {
  const bad: string[] = []
  page.on('pageerror', (e) => bad.push(`crash: ${e.message}`))
  page.on('console', (m) => { if (m.type() === 'error' && !/status of 401/.test(m.text())) bad.push(m.text()) })
  page.on('response', (r) => { if (r.status() >= 500) bad.push(`${r.status()} ${r.url()}`) })
  return bad
}

export async function call<T>(page: Page, path: string, init: Parameters<APIRequestContext['fetch']>[1] = {}): Promise<T> {
  const r = await page.request.fetch(`/api/v1${path}`, { ...init, headers: headers(page) })
  expect(r.ok(), `${path}: ${r.status()}`).toBeTruthy()
  return r.status() === 204 ? (undefined as T) : r.json()
}

/** Clicks points of the map given in degrees, after bringing the first of them to the middle. */
export async function clickMap(page: Page, points: [number, number][], zoom = 15) {
  const box = page.getByTestId('map')
  await box.evaluate((el, v) => (el as unknown as { atlasMap: { stop: () => { jumpTo: (x: object) => void } } }).atlasMap.stop().jumpTo(v), { center: points[0], zoom })
  for (const p of points) {
    const at = await box.evaluate((el, ll) => { const q = (el as unknown as { atlasMap: { project: (x: [number, number]) => { x: number; y: number } } }).atlasMap.project(ll); return { x: q.x, y: q.y } }, p)
    await box.click({ position: at })
    await page.waitForTimeout(350) // two quick clicks would be a double click, which ends a drawing
  }
}
export const mapReady = (page: Page) => expect.poll(() => page.getByTestId('map').evaluate((el) => { const m = (el as unknown as { atlasMap?: { areTilesLoaded: () => boolean; isMoving: () => boolean; getStyle: () => { layers: unknown[] } } }).atlasMap; return !!m && !m.isMoving() && m.getStyle().layers.length > 3 && m.areTilesLoaded() })).toBe(true)
