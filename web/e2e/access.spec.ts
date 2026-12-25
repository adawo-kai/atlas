import { expect, test, type Page } from '@playwright/test'
import { call, city, headers, newcomer, register, say, watch } from './helpers'

test('a stranger sees nothing of another organization', async ({ browser }) => {
  const mine = await (await browser.newContext()).newPage()
  const other = await (await browser.newContext()).newPage()
  await Promise.all([register(mine, newcomer()), register(other, newcomer())])
  const org = await call<{ id: string }>(mine, '/organizations', { method: 'POST', data: { name: 'Closed office', default_locale: 'en' } })
  const ws = await call<{ id: string }>(mine, `/organizations/${org.id}/workspaces`, { method: 'POST', data: { name: 'Closed city', city: 'Town', bbox: [74.5, 42.8, 74.6, 42.9] } })
  await other.goto(`/w/${ws.id}/overview`)
  await expect(other.getByText(say('ws.missing'))).toBeVisible()
  await expect(other.getByText('Closed city')).toHaveCount(0)
  for (const p of ['', '/datasets', '/layers', '/analyses', '/reports', '/scenarios', '/activity']) expect((await other.request.get(`/api/v1/workspaces/${ws.id}${p}`)).status()).toBe(404)
  await mine.request.post(`/api/v1/organizations/${org.id}/delete`, { headers: headers(mine), data: { name: 'Closed office' } })
})

test('the front page and sign-in in both languages, without errors', async ({ page }) => {
  const bad = watch(page)
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Try changes')
  await page.getByRole('button', { name: 'Русский' }).or(page.getByText('Русский')).first().click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText(/[а-я]/)
  await page.goto('/login')
  await expect(page.locator('html')).toHaveAttribute('lang', 'ru')
  expect(bad).toEqual([])
})

test('work on a phone: menu, layers and no sideways scrolling', async ({ browser }) => {
  const page = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage()
  await register(page, newcomer())
  const org = await call<{ id: string }>(page, '/organizations', { method: 'POST', data: { name: 'Phone office', default_locale: 'en' } })
  const ws = await call<{ id: string }>(page, `/organizations/${org.id}/workspaces`, { method: 'POST', data: { name: 'Phone city', city: 'Town', bbox: [74.5, 42.8, 74.6, 42.9] } })
  for (const p of ['overview', 'data', 'urban', 'scenarios', 'reports', 'team', 'settings?tab=members']) {
    await page.goto(`/w/${ws.id}/${p}`)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    expect(await page.locator('.sheet').evaluate((e) => e.scrollWidth - e.clientWidth), p).toBeLessThanOrEqual(1)
  }
  await page.getByRole('button', { name: say('nav.menu') }).click()
  await page.getByRole('link', { name: say('nav.map') }).click()
  await page.getByRole('button', { name: say('layers.title') }).click()
  await expect(page.getByRole('heading', { name: say('layers.title') })).toBeVisible()
  await page.request.post(`/api/v1/organizations/${org.id}/delete`, { headers: headers(page), data: { name: 'Phone office' } })
})

const enter = async (page: Page, email: string, password: string) => {
  await page.getByLabel(say('auth.email')).fill(email)
  await page.getByLabel(say('auth.password')).fill(password)
  await page.getByRole('button', { name: say('auth.login') }).click()
}

test('2. sign out and sign in', async ({ page }) => {
  const { ws, person } = city()
  await page.goto('/login')
  await enter(page, person.email, person.password)
  await page.waitForURL('**/w')
  await page.getByRole('button', { name: person.name }).click()
  await page.getByRole('button', { name: say('auth.logout') }).click()
  await page.waitForURL(/\/login|\/$/)
  await page.goto(`/w/${ws}/map`)
  await page.waitForURL('**/login?next=*')
  await enter(page, person.email, 'not the password')
  await expect(page.getByRole('alert').filter({ hasText: /\w/ })).toBeVisible()
  await enter(page, person.email, person.password)
  await page.waitForURL(`**/w/${ws}/map`)
})
