import { expect, test } from '@playwright/test'
import { call, clickMap, headers, mapReady, newcomer, register, say, watch } from './helpers'

// The way of one planner through the second version, in one sitting and in a city of their own.
test('mission: sign in, two scenarios, layers, analysis, data quality, report', async ({ page }) => {
  test.setTimeout(300_000)
  const bad = watch(page)
  const person = newcomer()
  const form = page.getByRole('dialog')
  let ws = ''
  const go = (path: string) => page.goto(`/w/${ws}/${path}`)

  await register(page, person)
  await page.getByLabel(say('org.name')).fill('Mission office')
  await page.getByRole('button', { name: say('common.continue') }).click()
  await page.getByRole('button', { name: say('start.openDemo') }).click()
  await page.waitForURL('**/overview')
  ws = /\/w\/([^/]+)/.exec(page.url())![1]
  await expect(page.getByText(say('overview.farTitle')).first()).toBeVisible({ timeout: 75_000 })
  await page.context().clearCookies()

  await test.step('1 and 2. sign in and open the workspace', async () => {
    await page.goto(`/login?next=/w/${ws}/overview`)
    await page.getByLabel(say('auth.email')).fill(person.email)
    await page.getByLabel(say('auth.password')).fill(person.password)
    await page.getByRole('button', { name: say('auth.login') }).click()
    await page.waitForURL('**/overview')
    await expect(page.locator('.choices button').first()).toBeVisible()
  })

  const draw = async (name: string, object: string, corners: [number, number][]) => {
    await go('scenarios')
    await page.getByRole('button', { name: say('scenario.new') }).first().click()
    await form.getByLabel(say('common.name')).fill(name)
    await form.getByRole('button', { name: say('common.create') }).click()
    await page.waitForURL(/scenarios\/[0-9a-f-]{36}$/)
    await mapReady(page)
    await page.getByRole('button', { name: say('scenario.add'), exact: true }).click()
    await page.getByRole('button', { name: say('category.park'), exact: true }).click()
    await clickMap(page, corners)
    await page.getByRole('button', { name: say('map.finish') }).click()
    await form.getByLabel(say('common.name')).fill(object)
    await form.getByRole('button', { name: say('common.save') }).click()
    await expect(page.getByRole('button', { name: object })).toBeVisible()
  }
  const save = async () => {
    await page.getByRole('button', { name: say('scenario.saveVersion') }).click()
    await form.getByRole('button', { name: say('common.save') }).click()
    await expect(page.getByText(say('scenario.savedToast'))).toBeVisible()
  }

  await test.step('3 to 5. the studio: a scenario with an object', () => draw('North', 'Park north', [[74.622, 42.862], [74.628, 42.862], [74.628, 42.859], [74.622, 42.859]]))
  await test.step('6 and 7. change the object, save the version', async () => {
    await page.getByRole('button', { name: say('scenario.changeActions') }).click()
    await page.getByRole('button', { name: say('common.edit'), exact: true }).click()
    await form.getByLabel(say('common.name')).fill('Park north, larger')
    await form.getByRole('button', { name: say('common.save') }).click()
    await expect(page.getByRole('button', { name: 'Park north, larger' })).toBeVisible()
    await save()
  })
  await test.step('8. a second scenario', async () => {
    await draw('South', 'Park south', [[74.602, 42.858], [74.606, 42.858], [74.606, 42.856], [74.602, 42.856]])
    await save()
  })
  await test.step('9. both side by side', async () => {
    await go('scenarios')
    for (const name of ['North', 'South']) await page.getByRole('checkbox', { name: `Compare “${name}”` }).check()
    await page.getByRole('button', { name: say('plans.go') }).click()
    await expect(page.getByTestId('plans')).toContainText('2 differences')
    await page.getByRole('button', { name: say('compare.run'), exact: true }).click()
    const run = page.locator('[data-testid=run][data-kind=plans_comparison]')
    await expect(run).toContainText(say('result.hypothetical'))
    await expect(run.getByRole('table').first()).toContainText('South, 1')
  })
  await test.step('10 and 11. the layer manager: order and look', async () => {
    await go('map')
    await mapReady(page)
    const order = async () => (await call<{ items: { name: string }[] }>(page, `/workspaces/${ws}/layers`)).items.map((x) => x.name)
    const before = await order()
    const actions = page.getByRole('button', { name: say('layers.actions').replace('{name}', 'Water'), exact: true })
    await actions.click()
    await page.getByRole('button', { name: say('layers.up') }).click()
    await expect.poll(order).not.toEqual(before)
    await actions.click()
    await page.getByRole('button', { name: say('layers.settings') }).click()
    await form.getByLabel(say('layers.zoomFrom'), { exact: true }).fill('12')
    await page.keyboard.press('Escape')
    await page.reload()
    await expect.poll(async () => (await call<{ items: { name: string; min_zoom: number }[] }>(page, `/workspaces/${ws}/layers`)).items.find((x) => x.name === 'Water')!.min_zoom).toBe(12)
  })
  await test.step('12. an analysis', async () => {
    await go('urban')
    await page.getByRole('button', { name: say('analysis.building_density'), exact: true }).click()
    await page.getByRole('button', { name: say('form.calculate') }).click()
    await expect(page.locator('[data-testid=run][data-kind=building_density] .kpi').first()).toBeVisible()
  })
  await test.step('13. the data quality center', async () => {
    await go('data?tab=quality')
    await page.getByTestId('quality').getByRole('link', { name: /buildings/i }).first().click()
    await page.waitForURL(/data\/quality\/[0-9a-f-]{36}$/)
    await expect(page.locator('li[data-code]').first()).toBeVisible()
  })
  await test.step('14. a report', async () => {
    await go('reports')
    await page.getByRole('button', { name: say('report.new') }).first().click()
    await form.getByLabel(say('report.kind')).selectOption('data_quality')
    await form.getByRole('button', { name: say('report.create') }).click()
    await page.waitForURL(/reports\/[0-9a-f-]+$/)
    await expect(page.getByTestId('report').locator('.bars').first()).toBeVisible()
    const file = await page.request.get(`/api/v1/workspaces/${ws}/reports/${page.url().split('/').pop()}/export/pdf`)
    expect((await file.body()).subarray(0, 4).toString()).toBe('%PDF')
  })

  expect(bad).toEqual([])
  const { org_id } = await call<{ org_id: string }>(page, `/workspaces/${ws}`)
  expect((await page.request.post(`/api/v1/organizations/${org_id}/delete`, { headers: headers(page), data: { name: 'Mission office' } })).ok()).toBe(true)
})
