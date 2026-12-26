import { expect, test } from '@playwright/test'
import { call, city, open, say, STATE, watch } from './helpers'

// Data Quality Center: spoiled data is imported, checked, looked at on the map, corrected and put back.
test.use({ storageState: STATE })
let bad: string[]
test.beforeEach(({ page }) => { bad = watch(page) })
test.afterEach(() => expect(bad).toEqual([]))

const point = (id: string, name: string, x: number, y: number) => ({ type: 'Feature', id, properties: { name, amenity: 'school' }, geometry: { type: 'Point', coordinates: [x, y] } })
const file = { type: 'FeatureCollection', features: [point('1', 'First  school', 74.62, 42.86), point('2', 'Second school', 74.622, 42.861), point('3', 'Second school', 74.622, 42.861), point('4', 'Turned school', 42.862, 74.624)] }

test('data quality: import, check, object on the map, corrected version, and back', async ({ page }) => {
  await open(page, 'data')
  await page.getByRole('button', { name: say('data.add') }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(say('data.file')).setInputFiles({ name: 'schools.geojson', mimeType: 'application/geo+json', buffer: Buffer.from(JSON.stringify(file)) })
  await dialog.getByLabel(say('common.name')).fill('Spoiled schools')
  await dialog.getByRole('button', { name: say('data.upload') }).click()
  await page.getByRole('tab', { name: say('quality.title') }).click()
  // New data is checked without being asked.
  const link = page.getByTestId('quality').getByRole('link', { name: 'Spoiled schools' })
  await expect(link).toBeVisible({ timeout: 60_000 }) // one worker does all the work in turn, other tests give it long jobs
  await link.click()
  await page.waitForURL(/data\/quality\/[0-9a-f-]{36}$/)
  const finding = (code: string) => page.locator(`li[data-code="${code}"]`)
  for (const code of ['swapped_coordinates', 'same_geometry', 'untidy_name', 'no_license']) await expect(finding(code)).toBeVisible()

  await finding('same_geometry').getByRole('button', { name: say('quality.show') }).click()
  await finding('same_geometry').getByRole('link', { name: say('quality.onMap') }).click()
  await page.waitForURL(/map\?object=/)
  await expect(page.getByRole('complementary', { name: say('object.title') }).getByRole('heading', { name: 'Second school' })).toBeVisible()
  await page.goBack()

  const boxes = page.getByRole('checkbox')
  await expect(boxes).toHaveCount(3)
  for (const b of await boxes.all()) await b.check()
  await page.getByRole('button', { name: say('quality.make') }).click()
  await page.getByRole('dialog').getByRole('button', { name: say('quality.make') }).click()
  await page.getByRole('link', { name: say('quality.newest') }).click()
  await expect(finding('no_license')).toBeVisible()
  await expect(finding('same_geometry')).toHaveCount(0)

  await page.getByRole('link', { name: say('quality.toDataset') }).click()
  await expect(page.getByText(say('quality.madeFrom').replace('{n}', '1'))).toBeVisible()
  await page.getByRole('button', { name: say('data.use') }).click()
  await expect(page.getByText(say('data.activated'))).toBeVisible()
  const { items } = await call<{ items: { name: string; outdated: boolean }[] }>(page, `/workspaces/${city().ws}/quality`)
  expect(items.find((x) => x.name === 'Spoiled schools')!.outdated).toBe(true)
})

test('reports: districts with charts, data quality as a file', async ({ page }) => {
  for (const kind of ['districts', 'data_quality']) {
    await open(page, 'reports')
    await page.getByRole('button', { name: say('report.new') }).first().click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel(say('report.kind')).selectOption(kind)
    await dialog.getByRole('button', { name: say('report.create') }).click()
    await page.waitForURL(/reports\/[0-9a-f-]+$/)
    const paper = page.getByTestId('report')
    await expect(paper.locator('.bars').first()).toBeVisible()
    await expect(paper).not.toContainText('undefined')
    const id = page.url().split('/').pop()
    const file = await page.request.get(`/api/v1/workspaces/${city().ws}/reports/${id}/export/${kind === 'districts' ? 'pdf' : 'csv'}`)
    expect(file.status()).toBe(200)
  }
})
