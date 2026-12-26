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
  await lines.filter({ hasText: say('far.school') }).click()
  await expect(page.getByRole('heading', { name: say('far.school') })).toBeVisible()
  await expect(page.getByRole('link', { name: say('overview.where_school') })).toBeVisible()
  await lines.filter({ hasText: say('far.park') }).click()
  await page.getByRole('link', { name: say('overview.where_park') }).click()
  await expect(page.getByLabel(say('form.newService'))).toHaveValue('park')
  await page.getByLabel(say('form.places')).fill('2')
  await page.getByRole('button', { name: say('form.calculate') }).click()
  const run = page.locator('[data-testid=run][data-kind=site_search]')
  await expect(run).toBeVisible({ timeout: 60_000 })
  await run.getByRole('button', { name: /^Make a scenario/ }).click()
  await page.waitForURL(/scenarios\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('button', { name: 'Place 1' })).toBeVisible()
})

test('a bus line is asked for when the city has none', async ({ page }) => {
  await open(page, 'mobility?kind=transit_reach')
  await expect(page.getByLabel(say('form.wait'))).toHaveValue('7')
  await expect(page.getByLabel(say('form.tripMinutes'))).toHaveValue('30')
})
