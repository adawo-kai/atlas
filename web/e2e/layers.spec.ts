import { expect, test } from '@playwright/test'
import { call, city, mapReady, open, say, STATE, watch } from './helpers'

// After the other steps, because saved settings change every layer of the city at once.
test.use({ storageState: STATE })
let bad: string[]
test.beforeEach(({ page }) => { bad = watch(page) })
test.afterEach(() => expect(bad).toEqual([]))
const api = (path: string) => `/workspaces/${city().ws}${path}`

test('the layer manager: look, zoom, order, copy, saved settings', async ({ page }) => {
  await open(page, 'map')
  await mapReady(page)
  const items = page.locator('.layer')
  const names = async () => (await items.allInnerTexts()).map((x) => x.split('\n')[0].replace(/ [\d,]+$/, '').trim())
  const actions = (name: string) => page.getByRole('button', { name: say('layers.actions').replace('{name}', name) })
  await page.getByRole('button', { name: say('sets.title') }).click()
  await page.getByLabel(say('sets.name')).fill('Before the test')
  await page.getByRole('button', { name: say('common.save'), exact: true }).click()
  await expect(page.getByText(say('sets.saved'))).toBeVisible()
  await page.keyboard.press('Escape')
  const before = await names()
  await actions('Water').click()
  await page.getByRole('button', { name: say('layers.settings') }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(say('layers.zoomFrom'), { exact: true }).fill('16')
  await dialog.getByLabel(say('layers.zoomTo'), { exact: true }).fill('20')
  await dialog.getByRole('button', { name: say('layers.copy') }).click()
  await expect(dialog).toBeHidden()
  await expect.poll(names).toContain('Water, copy')
  await actions('Water, copy').click()
  await page.getByRole('button', { name: say('layers.down') }).click()
  await page.reload()
  await mapReady(page)
  const water = (await call<{ items: { name: string; min_zoom: number; max_zoom: number }[] }>(page, api('/layers'))).items.find((l) => l.name === 'Water')!
  expect([water.min_zoom, water.max_zoom]).toEqual([16, 20])
  await actions('Water, copy').click()
  await page.getByRole('button', { name: say('layers.settings') }).click()
  await dialog.getByRole('button', { name: say('layers.remove') }).click()
  await page.getByRole('dialog').last().getByRole('button', { name: say('layers.remove') }).click()
  await expect.poll(names).toEqual(before)
  await page.getByRole('button', { name: say('sets.title') }).click()
  await page.getByRole('button', { name: 'Before the test', exact: true }).click()
  await expect(page.getByText(say('sets.applied'))).toBeVisible()
  await expect.poll(async () => (await call<{ items: { name: string; min_zoom: number }[] }>(page, api('/layers'))).items.find((l) => l.name === 'Water')!.min_zoom).toBe(0)
})
