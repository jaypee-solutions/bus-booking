import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { de } from '../src/de'

test('inspect mail readiness, save retention and find the change in the audit', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByText(de.login).press('Enter')
  await page.getByRole('link', { name: 'operators' }).click()
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button('Benachrichtigungen').press('Enter')
  await expect(page.getByText(/kein E-Mail-Versand/)).toBeVisible()
  await button('Datenschutz').press('Enter')
  await page.getByLabel(/Einladungen \(Tage\)/).fill('31')
  await button('Fristen speichern').press('Enter')
  await expect(page.getByText('Fristen gespeichert.')).toBeVisible()
  await button('Änderungsprotokoll').press('Enter')
  await expect(
    page.getByRole('heading', { name: 'Aufbewahrungsfristen geändert' }).first(),
  ).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.screenshot({ path: test.info().outputPath('operations.png'), fullPage: true })
})
