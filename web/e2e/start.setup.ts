import { expect, test } from '@playwright/test'
import { writeFileSync } from 'node:fs'
import { call, CITY, newcomer, register, say, STATE } from './helpers'

test('1. registration, organization and the demonstration city', async ({ page }) => {
  const person = newcomer()
  await register(page, person)
  await page.getByLabel(say('org.name')).fill('Test office')
  await page.getByRole('button', { name: say('common.continue') }).click()
  await page.getByRole('button', { name: say('start.openDemo') }).click()
  await page.waitForURL('**/overview')
  const ws = /\/w\/([^/]+)/.exec(page.url())![1]
  await expect(page.getByText(say('overview.farTitle')).first()).toBeVisible({ timeout: 75_000 })
  await expect(page.locator('.choices button').first()).toBeVisible()
  await page.context().storageState({ path: STATE })
  const w = await call<{ org_id: string }>(page, `/workspaces/${ws}`)
  writeFileSync(CITY, JSON.stringify({ ws, org: w.org_id, person }))
})
