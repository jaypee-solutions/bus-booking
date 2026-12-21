import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { de } from '../src/de'

test('admin invites, edits, suspends and reactivates a verified guest', async ({
  page,
  browser,
}) => {
  await page.goto('/')
  await page.getByText(de.login).press('Enter')
  await page.getByRole('link', { name: 'operators' }).click()
  await page.getByText(de.users).press('Enter')
  const addresses = page.getByLabel(de.addresses)
  await addresses.fill('Guest@example.org; guest@example.org\nbad')
  await page.getByText(de.invite).click()
  await expect(page.getByRole('alert')).toContainText(de.duplicate)
  await addresses.fill('Guest@example.org;withdraw@example.org')
  await page.getByText(de.invite).press('Enter')
  const guest = page.getByRole('group', { name: 'guest@example.org' })
  await guest.getByLabel(de.name).fill('Gast')
  await guest.getByLabel(de.note).fill('Intern')
  await guest.getByText(de.save).click()
  await expect(guest.getByText(de.save, { exact: true })).toBeEnabled()
  page.on('dialog', (dialog) => dialog.accept())
  await page.getByRole('group', { name: 'withdraw@example.org' }).getByText(de.withdraw).click()
  await expect(page.getByText(de.waiting)).toHaveCount(1)
  await expect(
    page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  ).resolves.toBe(true)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.screenshot({ path: test.info().outputPath('users.png'), fullPage: true })
  const other = await browser.newPage({
    ignoreHTTPSErrors: true,
    baseURL: new URL(page.url()).origin,
  })
  try {
    await other.goto('/')
    await other.getByText(de.login).click()
    await other.getByRole('link', { name: 'guest' }).click()
    await expect(other.getByText(de.unassigned)).toBeVisible()
    await page.reload()
    await page.getByText(de.users).click()
    await expect(guest.getByLabel(de.name)).toHaveValue('Gast')
    await guest.getByText(de.suspend).click()
    await expect(guest.getByText(de.disabled)).toBeVisible()
    await other.reload()
    await expect(other.getByText(de.expired)).toBeVisible()
    await guest.getByText(de.activate).click()
    await expect(guest.getByText(de.proof)).toBeVisible()
    await page.getByRole('button', { name: de.verify }).click()
    await page.getByRole('link', { name: 'operators' }).click()
    await page.getByText(de.users).click()
    await guest.getByText(de.activate).click()
    await expect(guest.getByText(de.enabled)).toBeVisible()
    await other.reload()
    await expect(other.getByText(de.expired)).toBeVisible()
    await other.getByText(de.login).click()
    await other.getByRole('link', { name: 'guest' }).click()
    await expect(other.getByText(de.unassigned)).toBeVisible()
  } finally {
    await other.close()
  }
})

for (const role of ['operators', 'unassigned', 'rejected'])
  test(`Pocket ID · ${role}`, async ({ page }) => {
    await page.goto('/')
    const login = page.getByRole('button', { name: 'Mit Pocket ID anmelden' })
    await login.press('Enter')
    await page.getByRole('link', { name: role }).click()
    if (role === 'rejected') {
      await expect(page.getByText('Kein Zugriff')).toBeVisible()
      await page.goto('/')
      await expect(login).toBeVisible()
      return
    }
    const verify = page.getByRole('button', { name: 'Identität erneut bestätigen' })
    if (role === 'operators') {
      await verify.click()
      await page.getByRole('link', { name: role }).click()
      await expect(page.getByText('Identität bestätigt')).toBeVisible()
    } else {
      await expect(page.getByText(/Kein Zugriff/)).toBeVisible()
      await expect(verify).toHaveCount(0)
    }
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
    await page.getByRole('button', { name: 'Abmelden' }).click()
    await expect(page.getByText('Signed out')).toBeVisible()
    await page.goto('/')
    await expect(login).toBeVisible()
  })
