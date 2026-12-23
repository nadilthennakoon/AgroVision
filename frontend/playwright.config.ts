import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  use: {
    baseURL: process.env.AGROVISION_E2E_URL ?? 'http://127.0.0.1:8080',
    channel: process.env.AGROVISION_E2E_CHANNEL || undefined,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { browserName: 'chromium' } }],
})
