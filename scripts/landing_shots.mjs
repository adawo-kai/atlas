// node scripts/landing_shots.mjs : takes the pictures of the front page from the running application, in both languages.
// A temporary person and organization are made for them; the organization is deleted at the end.
import { randomBytes } from 'node:crypto'
import { mkdirSync } from 'node:fs'
import { createRequire } from 'node:module'
const need = createRequire(new URL('../web/package.json', import.meta.url))
const { chromium } = need('@playwright/test'), sharp = need('sharp')
const base = process.env.ATLAS_WEB_URL ?? 'http://127.0.0.1:3010'
const out = new URL('../web/public/shots/', import.meta.url)
mkdirSync(out, { recursive: true })
const TEXT = {
  en: { org: 'City planning office', search: 'Friendship', ask: 'Which areas have limited access to parks?', compare: 'Before and after' },
  ru: { org: 'Отдел планирования города', search: 'Сквер Дружбы', ask: 'Какие районы плохо обеспечены парками?', compare: 'До и после' },
}
const browser = await chromium.launch({ channel: process.env.CI ? undefined : 'chrome', args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] })

async function make(locale) {
  const x = TEXT[locale], ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: locale === 'ru' ? 'ru-RU' : 'en-US', reducedMotion: 'reduce' })
  await ctx.addCookies([{ name: 'locale', value: locale, url: base }])
  const call = async (method, path, data) => {
    const r = await ctx.request.fetch(`${base}/api/v1${path}`, { method, data, headers: { 'X-Atlas-Request': '1', Origin: base, 'x-atlas-locale': locale } })
    if (!r.ok()) throw new Error(`${path} ${r.status()} ${await r.text()}`)
    return r.status() === 204 ? null : r.json()
  }
  await call('POST', '/auth/register', { name: locale === 'ru' ? 'Анна' : 'Anna', email: `shots-${randomBytes(5).toString('hex')}@example.com`, password: randomBytes(12).toString('hex'), locale })
  const org = await call('POST', '/organizations', { name: x.org, default_locale: locale })
  try {
    const { workspace } = await call('POST', `/organizations/${org.id}/demo`), W = `/workspaces/${workspace.id}`
    const idle = async () => { for (;;) { const { items } = await call('GET', `${W}/jobs?limit=20`); if (items.length && items.every((j) => !['queued', 'running'].includes(j.status))) return; await new Promise((r) => setTimeout(r, 700)) } }
    await idle()
    await idle() // the import puts the first calculations into the queue when it ends
    const [scenario] = (await call('GET', `${W}/scenarios`)).items
    const [report] = [await call('POST', `${W}/reports`, { kind: 'scenario', locale, scenario_version_id: scenario.versions.find((v) => !v.draft).id, minutes: 10 })]
    const { conversation } = await call('POST', `${W}/ai/ask`, { text: x.ask })
    await idle()
    const shot = async (name, path, prepare) => {
      const page = await ctx.newPage()
      await page.goto(`${base}/w/${workspace.id}/${path}`, { waitUntil: 'networkidle' })
      await prepare?.(page)
      await page.waitForTimeout(2500)
      await sharp(await page.screenshot()).webp({ quality: 82 }).toFile(decodeURIComponent(new URL(`${locale}-${name}.webp`, out).pathname).replace(/^\/([A-Z]:)/i, '$1'))
      await page.close()
    }
    await shot('explorer', 'map', async (p) => { await p.getByRole('searchbox').fill(x.search); await p.locator('.search ul button').first().click(); await p.waitForTimeout(1200); await p.getByTestId('map').evaluate((el) => el.atlasMap.jumpTo({ zoom: 15.2 })) })
    await shot('scenario', `scenarios/${scenario.id}`, async (p) => { await p.getByRole('tab', { name: x.compare }).click(); await p.getByTestId('run').waitFor(); await p.locator('[data-testid=run] [data-testid=map]').first().evaluate((el) => el.scrollIntoView({ block: 'center' })) })
    await shot('copilot', 'copilot', async (p) => { await p.locator('aside li button').first().click(); await p.getByTestId('answer').first().waitFor(); await p.locator('.flow').evaluate((el) => { el.scrollTop = 0 }) })
    await shot('report', `reports/${report.id}`, (p) => p.getByTestId('report').waitFor())
    console.log(locale, 'ready', conversation.id.slice(0, 8))
  } finally {
    await call('POST', `/organizations/${org.id}/delete`, { name: x.org })
  }
}
await Promise.all(['en', 'ru'].map(make))
await browser.close()
