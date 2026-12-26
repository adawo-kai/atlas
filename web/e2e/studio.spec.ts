import { expect, test, type Page } from '@playwright/test'
import { call, city, clickMap, mapReady, open, say, STATE, watch } from './helpers'

// Scenario Studio, by one person from beginning to end, and by two people at once.
test.use({ storageState: STATE })
let bad: string[]
test.beforeEach(({ page }) => { bad = watch(page) })
// A refused edit of somebody else's change is an answer (409), not a failure; the browser prints it as an error all the same.
test.afterEach(() => expect(bad.filter((x) => !/status of 409/.test(x))).toEqual([]))

interface Plan { id: string; revision: number; versions: { id: string; number: number }[] }
const api = (path: string) => `/workspaces/${city().ws}${path}`
const box = (x: number, y: number, d = 0.002) => ({ type: 'Polygon', coordinates: [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]] })
const makePlan = async (page: Page, name: string, objects: [string, string, number][] = []) => {
  const s = await call<Plan>(page, api('/scenarios'), { method: 'POST', data: { name } })
  for (const [category, title, x] of objects) await call(page, api(`/scenarios/${s.id}/changes`), { method: 'POST', data: { op: 'add', category, name: title, geometry: box(x, 42.86) } })
  return s
}

test('a scenario: draw, edit, undo, redo, save, history, approve', async ({ page }) => {
  await open(page, 'scenarios')
  await page.getByRole('button', { name: say('scenario.new') }).first().click()
  await page.getByRole('dialog').getByLabel(say('common.name')).fill('Studio one')
  await page.getByRole('dialog').getByRole('button', { name: say('common.create') }).click()
  await page.waitForURL(/scenarios\/[0-9a-f-]{36}$/)
  await mapReady(page)
  const undo = page.getByRole('button', { name: say('scenario.undo'), exact: true }), redo = page.getByRole('button', { name: say('scenario.redo'), exact: true })
  await expect(undo).toBeDisabled()
  await page.getByRole('button', { name: say('scenario.add'), exact: true }).click()
  await page.getByRole('button', { name: say('scenario.free_line'), exact: true }).click()
  await clickMap(page, [[74.622, 42.862], [74.626, 42.862], [74.626, 42.860]])
  await page.getByRole('button', { name: say('map.finish') }).click()
  const form = page.getByRole('dialog')
  await form.getByLabel(say('common.name')).fill('Tram line')
  await form.getByLabel(say('scenario.kind'), { exact: true }).fill('tram')
  await form.getByLabel(say('scenario.reason'), { exact: true }).fill('Fewer cars')
  await form.getByRole('button', { name: say('common.save') }).click()
  const line = page.getByRole('button', { name: 'Tram line' })
  await expect(line).toBeVisible()
  await page.getByRole('button', { name: say('scenario.changeActions') }).click()
  await page.getByRole('button', { name: say('common.edit'), exact: true }).click()
  await form.getByLabel(say('common.name')).fill('Tram to the park')
  await form.getByRole('button', { name: say('common.save') }).click()
  await expect(page.getByRole('button', { name: 'Tram to the park' })).toBeVisible()
  await undo.click()
  await expect(line).toBeVisible()
  await undo.click()
  await expect(line).toBeHidden()
  await redo.click()
  await expect(line).toBeVisible()
  await page.keyboard.press('Control+y')
  await expect(page.getByRole('button', { name: 'Tram to the park' })).toBeVisible()
  await page.getByRole('button', { name: say('scenario.saveVersion') }).click()
  await form.getByRole('button', { name: say('common.save') }).click()
  await expect(page.getByText(say('scenario.savedToast'))).toBeVisible()
  await page.getByRole('tab', { name: say('planlog.title') }).click()
  const log = page.getByTestId('plan-history')
  for (const k of ['planlog.created', 'planlog.add', 'planlog.edited', 'planlog.undone', 'planlog.redone', 'planlog.saved']) await expect(log).toContainText(say(k))
  await page.getByRole('tab', { name: say('scenario.editor') }).click()
  await page.getByRole('button', { name: say('common.more') }).click()
  await page.getByRole('button', { name: say('planstatus.to_approved') }).click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText(say('planstatus.approved'))
  await expect(page.getByRole('button', { name: say('scenario.add'), exact: true })).toBeHidden()
})

test('two scenarios side by side: drawings and figures', async ({ page }) => {
  await open(page, 'scenarios')
  await makePlan(page, 'Plan A', [['park', 'Shared park', 74.622], ['park', 'Park of A', 74.606]])
  const a = (await call<{ items: (Plan & { name: string })[] }>(page, api('/scenarios'))).items.find((s) => s.name === 'Plan A')!
  const b = await call<Plan>(page, api(`/scenarios/${a.id}/duplicate`), { method: 'POST', data: { name: 'Plan B' } })
  await call(page, api(`/scenarios/${b.id}/changes`), { method: 'POST', data: { op: 'add', category: 'building', name: 'House of B', geometry: box(74.612, 42.866, 0.0005) } })
  await page.reload()
  await page.getByRole('checkbox', { name: 'Compare “Plan A”' }).check()
  await page.getByRole('checkbox', { name: 'Compare “Plan B”' }).check()
  await page.getByRole('button', { name: say('plans.go') }).click()
  const plans = page.getByTestId('plans')
  await expect(plans).toContainText('1 difference')
  await expect(plans).toContainText('2 changes are the same')
  await expect(plans).toContainText('House of B')
  await page.getByRole('button', { name: say('compare.run'), exact: true }).click()
  const run = page.locator('[data-testid=run][data-kind=plans_comparison]')
  await expect(run).toContainText(say('result.hypothetical'))
  await expect(run.getByRole('table').first()).toContainText('Plan B, 1')
})

test('two people in one scenario: nobody overwrites the other', async ({ page }) => {
  await open(page, 'scenarios')
  const s = await makePlan(page, 'For two', [['park', 'Old name', 74.622]])
  await open(page, `scenarios/${s.id}`)
  await mapReady(page)
  await page.getByRole('button', { name: say('scenario.changeActions') }).click()
  await page.getByRole('button', { name: say('common.edit'), exact: true }).click()
  const form = page.getByRole('dialog')
  await expect(form.getByLabel(say('common.name'))).toHaveValue('Old name')
  const { current } = await call<{ current: { changes: { id: string }[] } }>(page, api(`/scenarios/${s.id}`))
  await call(page, api(`/scenarios/${s.id}/changes/${current.changes[0].id}`), { method: 'PATCH', data: { name: 'Name of the colleague' } })
  await form.getByLabel(say('common.name')).fill('My name')
  await form.getByRole('button', { name: say('common.save') }).click()
  await expect(form.getByRole('alert')).toContainText('Name of the colleague')
  await form.getByRole('button', { name: say('common.save') }).click() // seen and still wanted
  await expect(page.getByRole('button', { name: 'My name' })).toBeVisible()
})

test('all districts at once and places that lack services', async ({ page }) => {
  await open(page, 'urban')
  await page.getByRole('button', { name: say('analysis.district_profile'), exact: true }).click()
  await page.getByRole('button', { name: say('form.calculate') }).click()
  await expect(page.locator('[data-kind=district_profile]').getByRole('table').first()).toBeVisible()
  await open(page, 'mobility')
  await page.getByRole('button', { name: say('analysis.underserved'), exact: true }).click()
  await page.getByRole('button', { name: say('form.calculate') }).click()
  await expect(page.locator('[data-kind=underserved]')).toContainText(say('result.method'))
})
