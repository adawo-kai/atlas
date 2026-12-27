import { expect, test } from '@playwright/test'
import { open, say, STATE, watch } from './helpers'

// The plain first screen, and the way from "far from a park" to a scenario with new parks.
test.use({ storageState: STATE })
let bad: string[]
test.beforeEach(({ page }) => { bad = watch(page) })
test.afterEach(() => expect(bad).toEqual([]))

test('the first screen says what is far, and a found place becomes a scenario', async ({ page }) => {
  await open(page, 'overview')
  const lines = page.locator('.choices button')
  await expect(lines).toHaveCount(4)
  await lines.filter({ hasText: say('far.general_school') }).click()
  await expect(page.getByRole('heading', { name: say('far.general_school') })).toBeVisible()
  await expect(page.getByRole('link', { name: say('overview.where_general_school') })).toBeVisible()
  await lines.filter({ hasText: say('far.park') }).click()
  await page.getByRole('link', { name: say('overview.where_park') }).click()
  await expect(page.getByLabel(say('form.newService'))).toHaveValue('park')
  await page.getByLabel(say('form.places')).fill('2')
  await page.getByRole('button', { name: say('form.calculate') }).click()
  const run = page.locator('[data-testid=run][data-kind=site_search]')
  await page.waitForURL(/run=/) // until then the page shows the latest search of anybody, for example one made for a report
  await expect(run.locator('table').first().locator('tbody tr')).toHaveCount(2, { timeout: 60_000 })
  // The first place turns out to be a yard: the search brings another one in its stead.
  const first = await run.locator('table').first().innerText()
  await run.getByRole('checkbox', { name: 'Place 1' }).check()
  await run.getByRole('button', { name: say('refuse.again') }).click()
  await expect.poll(async () => (await run.count()) ? run.locator('table').first().innerText() : first, { timeout: 60_000 }).not.toBe(first)
  // A name in the table shows its place on the map, and the map says what is under the pointer.
  await run.getByRole('button', { name: /show on the map/ }).first().click()
  await page.waitForTimeout(1200)
  const map = (await run.locator('.gl canvas').boundingBox())!
  await page.mouse.move(map.x + map.width / 2, map.y + map.height / 2, { steps: 4 })
  await expect(page.getByTestId('tip')).toBeVisible()
  // A list of plots of one's own: only they are compared, and a line that is no place is named.
  await open(page, 'mobility?kind=site_search')
  const own = page.getByLabel(say('form.among'))
  await own.fill('somewhere')
  await expect(page.getByText(/Not a place in this city, lines: 1/)).toBeVisible()
  await expect(page.getByRole('button', { name: say('form.calculate') })).toBeDisabled()
  const [lat, lon] = first.match(/\d+\.\d{5}/g)!
  await own.fill(`${lat}, ${lon}`)
  await page.getByRole('button', { name: say('form.calculate') }).click()
  await expect(run.getByText(/Only the given places are compared: 1/)).toBeVisible({ timeout: 60_000 })
  await expect(run.locator('table').first().locator('tbody tr')).toHaveCount(1)
  await run.getByRole('button', { name: /^Make a scenario/ }).click()
  await page.waitForURL(/scenarios\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('button', { name: 'Place 1' })).toBeVisible()
})

test('a bus line is asked for when the city has none', async ({ page }) => {
  await open(page, 'mobility?kind=transit_reach')
  await expect(page.getByLabel(say('form.wait'))).toHaveValue('7')
  await expect(page.getByLabel(say('form.tripMinutes'))).toHaveValue('30')
})
