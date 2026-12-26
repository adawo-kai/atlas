import { expect, test } from '@playwright/test'
import { call, city, headers, open, say, STATE } from './helpers'

test.use({ storageState: STATE })

test('12. history of work, and everything is still there', async ({ page }) => {
  const { ws, org } = city()
  await open(page, 'team')
  await page.getByRole('tab', { name: say('activity.title') }).click()
  await page.getByRole('button', { name: say('common.showMore') }).click()
  for (const x of ['Test trees', 'Park for the test']) await expect(page.getByText(x).first()).toBeVisible()
  const [sets, scenarios, reports] = await Promise.all(['/datasets', '/scenarios', '/reports'].map((p) => call<{ items: unknown[] }>(page, `/workspaces/${ws}${p}`)))
  expect([sets.items.length, scenarios.items.length, reports.items.length]).toEqual([11, 6, 3])
  await page.request.post(`/api/v1/organizations/${org}/delete`, { headers: headers(page), data: { name: 'Test office' } })
  expect((await page.request.get(`/api/v1/workspaces/${ws}`)).status()).toBe(404)
})
