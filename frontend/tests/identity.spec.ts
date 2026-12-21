import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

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
