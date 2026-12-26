import { expect, test } from '@playwright/test'
import { city, clickMap, mapReady, open, say, STATE, watch } from './helpers'

// The steps of the acceptance list in one city, which start.setup.ts creates and finish.teardown.ts deletes.
test.use({ storageState: STATE })
let bad: string[]
test.beforeEach(({ page }) => { bad = watch(page) })
test.afterEach(() => expect(bad).toEqual([]))

test('3. the map: layers, search, an object and its source', async ({ page }) => {
  await open(page, 'map')
  await mapReady(page)
  const buildings = page.getByRole('checkbox', { name: /^Buildings/ })
  const shown = () => page.getByTestId('map').evaluate((el) => (el as unknown as { atlasMap: { queryRenderedFeatures: () => { layer: { id: string }; sourceLayer?: string; properties: { levels?: number } }[] } }).atlasMap.queryRenderedFeatures().length)
  await expect.poll(shown).toBeGreaterThan(0)
  const all = await shown()
  await buildings.uncheck()
  await expect.poll(shown).toBeLessThan(all)
  await page.reload()
  await expect(buildings).not.toBeChecked() // the choice is stored on the server
  await buildings.check()
  await page.getByRole('searchbox').fill('Friendship')
  await page.getByRole('button', { name: /Friendship/ }).first().click()
  const panel = page.getByRole('complementary', { name: say('object.title') })
  await expect(panel).toContainText('OpenStreetMap')
  await expect(panel).toContainText('ODbL')
  await panel.getByRole('button', { name: say('common.close') }).click()
  await page.getByRole('button', { name: say('map.measureLine') }).click()
  await clickMap(page, [[74.6035, 42.8745], [74.6085, 42.8745]])
  await expect(page.locator('.map .hint')).toContainText(/4\d\d\sm/)
  await page.getByRole('button', { name: say('common.cancel') }).click()
})

test('4. upload of a GeoJSON file with one broken record', async ({ page }) => {
  await open(page, 'data')
  await page.getByRole('button', { name: say('data.add') }).click()
  await page.getByLabel(say('data.file')).setInputFiles('e2e/fixtures/trees.geojson')
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(say('common.name')).fill('Test trees')
  await dialog.getByLabel(say('data.license')).fill('CC0')
  await dialog.getByRole('button', { name: say('data.upload') }).click()
  const row = page.getByRole('row', { name: /Test trees/ })
  await expect(row).toContainText(say('data.ready'))
  await expect(row).toContainText('3')
  await page.getByRole('tab', { name: say('data.jobs') }).click()
  await page.getByRole('row', { name: /trees\.geojson/ }).getByRole('button', { name: say('data.problems') }).click()
  await expect(page.getByRole('dialog').getByRole('row')).toHaveCount(2)
})

for (const [n, path, tab, kind] of [['5. building density', 'urban', 'analysis.building_density', 'building_density'], ['6. green space', 'environment', 'analysis.green_space', 'green_space'], ['7. walking access', 'mobility', 'analysis.accessibility', 'accessibility']] as const) {
  test(n, async ({ page }) => {
    await open(page, path)
    await page.getByRole('button', { name: say(tab), exact: true }).click()
    await page.getByRole('button', { name: say('form.calculate') }).click()
    const run = page.locator(`[data-testid=run][data-kind=${kind}]`)
    await expect(run.locator('.kpi').first()).toBeVisible()
    await expect(run).toContainText(say('result.method'))
    await expect(run).toContainText('OpenStreetMap')
  })
}

test('8 and 9. a scenario drawn on the map, saved and compared with the present state', async ({ page }) => {
  await open(page, 'scenarios')
  await page.getByRole('button', { name: say('scenario.new') }).first().click()
  await page.getByRole('dialog').getByLabel(say('common.name')).fill('Park for the test')
  await page.getByRole('dialog').getByRole('button', { name: say('common.create') }).click()
  await page.waitForURL(/scenarios\/[0-9a-f-]+$/)
  await mapReady(page)
  await page.getByRole('button', { name: say('scenario.add'), exact: true }).click()
  await page.getByRole('button', { name: say('category.park'), exact: true }).click()
  await clickMap(page, [[74.622, 42.862], [74.628, 42.862], [74.628, 42.859], [74.622, 42.859]])
  await page.getByRole('button', { name: say('map.finish') }).click()
  await page.getByRole('dialog').getByLabel(say('common.name')).fill('New park')
  await page.getByRole('dialog').getByRole('button', { name: say('common.save') }).click()
  await expect(page.getByRole('button', { name: 'New park' })).toBeVisible()
  await page.getByRole('button', { name: say('scenario.saveVersion') }).click()
  await page.getByRole('dialog').getByRole('button', { name: say('common.save') }).click()
  await expect(page.getByText(say('scenario.savedToast'))).toBeVisible()

  // the scenario against the present state
  await page.getByRole('tab', { name: say('compare.tab') }).click()
  await page.getByRole('button', { name: say('compare.run'), exact: true }).click()
  const run = page.locator('[data-testid=run][data-kind=scenario_comparison]')
  await expect(run).toContainText(say('result.hypothetical'))
  await expect(run.getByRole('table').first()).toBeVisible()
  await expect(run).toContainText('42 → 43')
})

test('10. a question to the assistant, answered from calculations', async ({ page }) => {
  await open(page, 'copilot')
  await page.getByLabel(say('copilot.question')).fill('Which areas have limited access to parks?')
  await page.getByRole('button', { name: say('copilot.ask'), exact: true }).click()
  await expect(page.getByTestId('answer')).toContainText(/District \d+\.\d%/) // the districts are named, not only the city as a whole
  const link = page.getByTestId('evidence').getByRole('link').first()
  await expect(link).toHaveAttribute('href', /analyses|data/)
  await link.click()
  await expect(page.getByTestId('run')).toContainText(say('result.method'))
})

test('11. a report and its files', async ({ page }) => {
  await open(page, 'reports')
  await page.getByRole('button', { name: say('report.new') }).first().click()
  await page.getByRole('dialog').getByRole('button', { name: say('report.create') }).click()
  await page.waitForURL(/reports\/[0-9a-f-]+$/)
  await expect(page.getByTestId('report')).toContainText('OpenStreetMap', { timeout: 75_000 }) // nine calculations, and other tests use the same workers
  const id = page.url().split('/').pop()
  for (const [kind, starts] of [['pdf', '%PDF'], ['html', '<!doctype'], ['csv', ''], ['geojson', '{']] as const) {
    const r = await page.request.get(`/api/v1/workspaces/${city().ws}/reports/${id}/export/${kind}`)
    expect(r.status(), kind).toBe(200)
    expect((await r.body()).subarray(0, 12).toString('latin1').toLowerCase().trimStart().startsWith(starts.toLowerCase()), kind).toBe(true)
  }
})
