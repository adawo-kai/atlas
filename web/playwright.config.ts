import { defineConfig } from '@playwright/test'

// The tests use the running application: python scripts/dev.py start
export default defineConfig({
  testDir: './e2e',
  outputDir: '../.local/e2e',
  timeout: 90_000,
  expect: { timeout: 30_000 },
  workers: 3,
  fullyParallel: true,
  projects: [
    { name: 'start', testMatch: /start\.setup\.ts/, teardown: 'finish' },
    { name: 'steps', testMatch: /\.spec\.ts/, testIgnore: /layers\.spec/, dependencies: ['start'] },
    { name: 'layers', testMatch: /layers\.spec\.ts/, dependencies: ['steps'] },
    { name: 'finish', testMatch: /finish\.teardown\.ts/ },
  ],
  reporter: 'list',
  use: {
    actionTimeout: 15_000,
    navigationTimeout: 20_000,
    baseURL: process.env.ATLAS_WEB_URL ?? 'http://127.0.0.1:3010',
    channel: process.env.CI ? undefined : 'chrome',
    viewport: { width: 1440, height: 900 },
    locale: 'en-US',
    screenshot: 'only-on-failure',
    // The program runs on this computer: a proxy of the system must not stand between.
    launchOptions: { args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--no-proxy-server'] },
  },
})
