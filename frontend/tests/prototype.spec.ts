import AxeBuilder from '@axe-core/playwright'
import { expect, type Page, test } from '@playwright/test'
import { de } from '../prototype/de'

const url = 'http://localhost:5181/prototype/'
async function accessibility(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual([])
}

test('switch layouts without stealing arrow keys from inputs', async ({ page }) => {
  await page.goto(url)
  await page.getByRole('button', { name: 'Vorige Ansicht' }).click()
  await expect(page).toHaveURL(/variant=C/)
  await page.getByLabel('Zweck').press('ArrowRight')
  await expect(page).toHaveURL(/variant=C/)
  await page.getByRole('button', { name: 'Nächste Ansicht' }).press('ArrowRight')
  await expect(page).toHaveURL(/variant=A/)
})

test('keyboard picks an available interval and confirms without a picker', async ({ page }) => {
  await page.goto(url)
  const slot = page.getByRole('button', { name: /09:00/ })
  await expect(slot).toBeVisible()
  await accessibility(page)
  for (let i = 0; i < 5; i++) await page.keyboard.press('Tab')
  await expect(slot).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Sportbus' })).toBeFocused()
  await expect(page.getByLabel('Von')).toHaveValue('09:00')
  await accessibility(page)
  for (
    let i = 0;
    i < 18 && !(await page.getByLabel('Zweck').evaluate((e) => e === document.activeElement));
    i++
  )
    await page.keyboard.press('Tab')
  await expect(page.getByLabel('Zweck')).toBeFocused()
  await page.keyboard.type('Training')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('status')).toContainText('bestätigt')
  await page.getByText('Meine Buchungen').click()
  await expect(page.getByText(/Training/)).toBeVisible()
})

test('role scope, loading, failure, empty and denial', async ({ page }) => {
  await page.goto(url)
  const scenario = page.getByLabel('Beispiel', { exact: true })
  for (const [key, text] of [
    ['visitor', 'Mit Pocket ID anmelden'],
    ['empty', 'Keine Ressourcen verfügbar.'],
    ['denied', de.denied],
    ['loading', 'Kalender wird geladen …'],
    ['error', 'Kalender konnte nicht geladen werden.'],
  ]) {
    await scenario.selectOption(key)
    await expect(page.getByText(text)).toBeVisible()
    await expect(page.getByRole('navigation').getByText('Verwaltung')).toHaveCount(0)
  }
  await page.getByText('Erneut versuchen').click()
  await expect(page.getByText('Zeit auswählen')).toBeVisible()
  for (const role of ['manager', 'admin']) {
    await scenario.selectOption(role)
    await page.getByRole('button', { name: 'Verwaltung' }).click()
    await expect(page.getByText('Benutzer und Rechte')).toHaveCount(role === 'admin' ? 1 : 0)
    await expect(page.getByText('Seminarraum')).toHaveCount(role === 'admin' ? 1 : 0)
  }
})

test.describe('360px touch', () => {
  test.use({ viewport: { width: 360, height: 720 }, hasTouch: true })
  for (const variant of ['A', 'B', 'C'])
    test(`choose a room and reserve · ${variant}`, async ({ page }) => {
      await page.goto(`${url}?variant=${variant}`)
      await page.getByLabel('Beispiel', { exact: true }).selectOption('many')
      await page.getByRole('button', { name: 'Seminarraum' }).tap()
      await expect(page.getByRole('button', { name: /09:00/ })).toBeVisible()
      await accessibility(page)
      await page.getByRole('button', { name: /09:00/ }).tap()
      await expect(page.getByLabel('Fahrer/in')).toHaveCount(0)
      await page.getByLabel('Zweck').fill('Training')
      await page.getByText('Buchung simulieren').tap()
      await expect(page.getByRole('status')).toContainText('bestätigt')
    })
  for (const scenario of ['expired', 'conflict'])
    test(`manual entry retains input · ${scenario}`, async ({ page }) => {
      await page.goto(url)
      await page.getByLabel('Beispiel', { exact: true }).selectOption(scenario)
      await page.getByText('Zeit selbst eingeben').tap()
      await page.getByLabel('Von').fill('14:00')
      await page.getByLabel('Bis').fill('13:00')
      await page.getByLabel('Zweck').fill('Training')
      const submit = page.getByText('Buchung simulieren')
      await submit.tap()
      await expect(page.getByRole('alert')).toContainText('Ende')
      await accessibility(page)
      await page.getByLabel('Bis').fill('15:00')
      await submit.tap()
      if (scenario === 'expired') {
        await expect(page.getByRole('alert')).toContainText('abgelaufen')
        await expect(page.getByLabel('Zweck')).toHaveCount(0)
        await page.getByText('Mit Pocket ID anmelden').tap()
      } else {
        await expect(page.getByRole('alert')).toContainText('belegt')
        await page.getByLabel('Von').fill('13:00')
        await page.getByLabel('Bis').fill('14:00')
      }
      await expect(page.getByLabel('Zweck')).toHaveValue('Training')
      await submit.tap()
      await expect(page.getByRole('status')).toContainText('bestätigt')
    })
})
