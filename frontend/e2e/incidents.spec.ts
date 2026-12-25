import { expect, test, type Page } from '@playwright/test'
import { resolve } from 'node:path'

const farmerEmail = process.env.AGROVISION_E2E_FARMER_EMAIL
const farmerPassword = process.env.AGROVISION_E2E_FARMER_PASSWORD
const officerEmail = process.env.AGROVISION_E2E_OFFICER_EMAIL
const officerPassword = process.env.AGROVISION_E2E_OFFICER_PASSWORD

async function signIn(page: Page, email: string, password: string) {
  await page.getByLabel(/email address/i).fill(email)
  await page.getByRole('button', { name: 'Continue', exact: true }).click()
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Continue', exact: true }).click()
}

test('a farmer follows one report from the landing page to officer advice', async ({ page, browser }, testInfo) => {
  test.skip(!(farmerEmail && farmerPassword && officerEmail && officerPassword), 'Configure Clerk accounts for the report workflow')
  test.setTimeout(100_000)
  const officer = await browser.newPage({ baseURL: String(testInfo.project.use.baseURL) })
  try {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/')
    await page.getByRole('region', { name: 'Get help with a crop problem.' }).getByRole('link', { name: 'Report a crop issue' }).click()
    await signIn(page, farmerEmail!, farmerPassword!)
    await expect(page.getByRole('heading', { name: 'Report a crop issue' })).toBeVisible()
    await page.getByRole('textbox', { name: 'Crop', exact: true }).fill('Tomato')
    await page.getByRole('textbox', { name: 'What’s happening?' }).fill('Synthetic spots on lower leaves.')
    await page.getByRole('button', { name: 'Send report' }).click()
    await expect(page.getByRole('alert')).toContainText('Choose a photo')
    await page.getByLabel('Crop photo').setInputFiles(resolve('public', 'leaf-cover.webp'))
    await expect(page.getByAltText('Selected crop photo')).toBeVisible()
    await page.getByRole('button', { name: 'Send report' }).click()
    await expect(page.getByRole('heading', { name: 'Tomato report' })).toBeVisible()
    await expect(page.getByAltText('Crop photo supplied for this case')).toBeVisible()
    await expect(page.getByText('Provisional photo analysis')).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    const casePath = new URL(page.url()).pathname
    await officer.goto('/incidents/sign-in')
    await signIn(officer, officerEmail!, officerPassword!)
    await expect(officer.getByRole('heading', { name: 'Reports to review' })).toBeVisible()
    await officer.locator('a[href="' + casePath + '"]').click({ timeout: 20_000 })
    await expect(officer.getByText('Provisional photo analysis')).toBeVisible({ timeout: 20_000 })
    await officer.getByRole('button', { name: 'Start review' }).click()
    await officer.getByRole('textbox', { name: 'Question for the farmer' }).fill('When did you first notice the symptoms?')
    await officer.getByRole('button', { name: 'Send question' }).click()
    await expect(page.getByText('When did you first notice the symptoms?', { exact: true })).toBeVisible({ timeout: 12_000 })
    await page.getByRole('textbox', { name: 'Your reply' }).fill('Yesterday after rain.')
    await page.getByRole('button', { name: 'Send reply' }).click()
    await expect(officer.getByText('Yesterday after rain.')).toBeVisible({ timeout: 12_000 })
    await officer.getByRole('textbox', { name: 'Guidance or explanation for the farmer' }).fill('Your report has been reviewed.')
    await officer.getByRole('button', { name: 'Publish decision' }).click()
    await expect(page.getByText('Your report has been reviewed.')).toBeVisible({ timeout: 12_000 })
    await page.getByRole('link', { name: 'Updates', exact: true }).click()
    await expect(page.getByText('Guidance ready', { exact: true }).first()).toBeVisible()
  } finally {
    await officer.close()
  }
})

