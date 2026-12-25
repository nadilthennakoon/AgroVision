import { expect, test } from '@playwright/test'

test('the landing page explains one reporting process', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Get help with a crop problem.' })).toBeVisible()
  await page.getByRole('link', { name: 'See how it works' }).click()
  const processHeading = page.getByRole('heading', { name: 'From photo to guidance' })
  await expect(processHeading).toBeInViewport()
  const header = await page.getByRole('banner').boundingBox()
  expect((await processHeading.boundingBox())!.y).toBeGreaterThanOrEqual(header!.height)
  await expect(page.getByText('An officer reviews your report')).toBeVisible()
  await page.getByRole('region', { name: 'Get help with a crop problem.' }).getByRole('link', { name: 'Report a crop issue' }).click()
  await expect(page).toHaveURL(/\/incidents\/sign-in\?from=%2Fincidents%2Fnew$/)
  await expect(page.getByText('Sign in to send a photo and details to an extension officer.')).toBeVisible()
})

test('retired research and history pages have no public view or API', async ({ page, request }) => {
  for (const path of ['/performance', '/history', '/about']) {
    await page.goto(path)
    await expect(page).toHaveURL(/\/$/)
    await expect(page.getByRole('heading', { name: 'Get help with a crop problem.' })).toBeVisible()
  }
  await page.goto('/detection')
  await expect(page).toHaveURL(/\/incidents\/sign-in\?from=%2Fincidents%2Fnew$/)
  for (const path of ['/api/v1/model/info', '/api/v1/model/reports', '/api/v1/classes', '/api/v1/ready']) {
    expect((await request.get(path)).status()).toBe(404)
  }
  expect((await request.post('/api/v1/predict')).status()).toBe(404)
})

test('the landing page fits a small phone', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 })
  await page.goto('/')
  await expect(page.getByRole('link', { name: 'Report a crop issue' }).first()).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  const footer = page.getByRole('contentinfo')
  await footer.scrollIntoViewIfNeeded()
  await expect(footer.getByRole('link', { name: 'Check your reports' })).toBeVisible()
  expect((await page.getByRole('banner').boundingBox())!.y).toBe(0)
  await footer.getByRole('link', { name: 'Back to top' }).click()
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
})

