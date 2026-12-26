import { expect, test, type Page } from '@playwright/test'
import { createHmac } from 'node:crypto'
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

/** What an authenticator app shows: RFC 6238 with 30 seconds and six digits. */
function appCode(secret: string, ahead = 0) {
  const bits = [...secret.replace(/\s/g, '')].map((c) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0')).join('')
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)))
  const step = Buffer.alloc(8)
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + ahead))
  const h = createHmac('sha1', key).update(step).digest()
  return String((h.readUInt32BE(h[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, '0')
}

test('two-step sign-in: set up, sign in with the app and with a recovery code', async ({ page, browser }) => {
  const bad = watch(page), person = newcomer()
  await register(page, person)
  const org = await call<{ id: string }>(page, '/organizations', { method: 'POST', data: { name: 'Safe office', default_locale: 'en' } })
  const ws = await call<{ id: string }>(page, `/organizations/${org.id}/workspaces`, { method: 'POST', data: { name: 'Safe city', city: 'Town', bbox: [74.5, 42.8, 74.6, 42.9] } })
  await page.goto(`/w/${ws.id}/settings`)
  const panel = page.getByRole('region', { name: say('twoStep.title') })
  await panel.getByLabel(say('settings.currentPassword')).fill(person.password)
  await panel.getByRole('button', { name: say('twoStep.setUp') }).click()
  await expect(panel.getByRole('img', { name: say('twoStep.qr') })).toBeVisible()
  expect(await panel.getByRole('img').evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(100) // the page rules let the picture through
  const secret = await panel.locator('.mono').innerText()
  await panel.getByLabel(say('twoStep.code')).fill(appCode(secret))
  await panel.getByRole('button', { name: say('twoStep.turnOn') }).click()
  await expect(panel.locator('.codes li')).toHaveCount(10)
  const recovery = await panel.locator('.codes li').first().innerText()
  await panel.getByRole('button', { name: say('twoStep.kept') }).click()
  await expect(panel.getByRole('button', { name: say('twoStep.turnOff') })).toBeVisible()

  for (const code of [appCode(secret, 1), recovery]) {
    const other = await (await browser.newContext()).newPage()
    await other.goto('/login')
    await enter(other, person.email, person.password)
    await expect(other.getByRole('heading', { name: say('twoStep.title') })).toBeVisible()
    await expect(other.getByRole('alert').filter({ hasText: /./ })).toHaveCount(0)
    await other.getByLabel(say('twoStep.code')).fill('wrong')
    await other.getByRole('button', { name: say('auth.login') }).click()
    await expect(other.getByText(say('errors.bad_code'))).toBeVisible()
    await other.getByLabel(say('twoStep.code')).fill(code)
    await other.getByRole('button', { name: say('auth.login') }).click()
    await other.waitForURL('**/w**')
    await other.context().close()
  }
  await page.request.post(`/api/v1/organizations/${org.id}/delete`, { headers: headers(page), data: { name: 'Safe office' } })
  expect(bad).toEqual([])
})

test('two people edit the same field: the second is told and keeps the text', async ({ page }) => {
  await register(page, newcomer())
  const org = await call<{ id: string }>(page, '/organizations', { method: 'POST', data: { name: 'Shared office', default_locale: 'en' } })
  const ws = await call<{ id: string }>(page, `/organizations/${org.id}/workspaces`, { method: 'POST', data: { name: 'Shared city', city: 'Town', bbox: [74.5, 42.8, 74.6, 42.9] } })
  await page.goto(`/w/${ws.id}/settings?tab=workspace`)
  const field = page.getByLabel(say('common.description')), save = page.getByRole('button', { name: say('common.save') })
  await field.fill('My text')
  await call(page, `/workspaces/${ws.id}`, { method: 'PATCH', data: { description: 'Their text' } })
  await save.click()
  await expect(page.getByRole('alert').filter({ hasText: 'Their text' })).toBeVisible()
  await expect(field).toHaveValue('My text')
  expect((await call<{ description: string }>(page, `/workspaces/${ws.id}`)).description).toBe('Their text')
  await save.click()
  await expect(page.getByText(say('settings.saved'), { exact: true })).toBeVisible()
  await field.fill('My second text') // the form remembers what it has saved itself
  await save.click()
  await expect.poll(async () => (await call<{ description: string }>(page, `/workspaces/${ws.id}`)).description).toBe('My second text')
  await page.request.post(`/api/v1/organizations/${org.id}/delete`, { headers: headers(page), data: { name: 'Shared office' } })
})
