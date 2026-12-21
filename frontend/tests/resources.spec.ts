import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { de } from '../src/de'

test.use({ hasTouch: true })
test('configure room and vehicle, archive and delegate one resource', async ({
  page,
  request,
  browser,
}) => {
  await page.goto('/')
  await page.getByText(de.login).press('Enter')
  await page.getByRole('link', { name: 'operators' }).click()
  await page.getByRole('link', { name: de.resources }).press('Enter')
  await expect(page.getByText(de.empty)).toBeVisible()
  await expect(page).toHaveTitle(`${de.resources} · Resource Booking`)
  const defaults = page.locator('form').filter({ has: page.getByLabel(de.language) })
  await defaults.getByLabel(de.language).selectOption('de-AT')
  await defaults.getByLabel(de.timezone).selectOption('Europe/Vienna')
  await defaults.getByRole('button').tap()
  await expect(defaults.getByRole('button')).toBeEnabled()
  for (const [template, name, slug] of [
    ['room', 'Studio', 'studio'],
    ['vehicle', 'Bus', 'sportbus'],
  ] as const) {
    await page.getByLabel(de.template).selectOption(template)
    await page.getByRole('button', { name: de.createType }).press('Enter')
    await page
      .getByRole('combobox', { name: de.type, exact: true })
      .selectOption({ label: de.templates[template] })
    await page.getByLabel(de.resourceName).fill(name)
    await page.getByLabel(de.slug).fill(slug)
    await page.getByRole('button', { name: de.createResource }).tap()
    await expect(page.getByRole('link', { name })).toHaveAttribute('href', `/resources/${slug}`)
  }
  await page.getByRole('link', { name: 'Studio' }).tap()
  await expect(page.locator('strong')).toHaveText('Europe/Vienna')
  await page.getByLabel(de.resourceName).fill('Seminarraum')
  await page.getByLabel(de.override).selectOption('America/New_York')
  await page.getByLabel(de.state).selectOption('active')
  await page.getByRole('button', { name: de.save }).press('Enter')
  await expect(page.getByText(de.bookable)).toBeVisible()
  await page.reload()
  await expect(page).toHaveURL(/\/resources\/studio$/)
  await expect(page.getByRole('heading', { name: 'Seminarraum' })).toBeVisible()
  await expect(page.getByText(`${de.organization}: Europe/Vienna`)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.screenshot({ path: test.info().outputPath('detail.png'), fullPage: true })
  page.on('dialog', (dialog) => dialog.accept())
  await page.getByLabel(de.state).selectOption('archived')
  await page.getByRole('button', { name: de.save }).tap()
  await expect(page.getByText(de.blocked)).toBeVisible()
  await page.getByRole('link', { name: de.resources }).click()
  await expect(page.getByRole('link', { name: 'Seminarraum' })).toBeVisible()
  await expect(page.getByLabel(de.language)).toHaveValue('de-AT')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.screenshot({ path: test.info().outputPath('inventory.png'), fullPage: true })
  await page.getByRole('link', { name: 'Bus' }).click()
  await expect(page.getByRole('heading', { name: 'Bus' })).toBeVisible()
  expect((await request.get('/resources/studio')).status()).toBe(401)
  expect((await page.request.get('/resources/unknown')).status()).toBe(404)
  await page.getByRole('link', { name: de.home }).click()
  await page.getByRole('button', { name: de.verify }).press('Enter')
  await page.getByRole('link', { name: 'operators' }).click()
  await page.getByText(de.permissions).tap()
  await page.getByLabel(de.permGroupName).fill('Team')
  await page.getByText(de.permCreateGroup).click()
  await page.getByLabel(`${de.permProviderGroup}: Team`).fill('caretaker')
  await page.getByRole('button', { name: new RegExp(de.permAddMapping) }).click()
  await page.getByRole('combobox', { name: de.permRole }).selectOption('manager')
  await page
    .getByRole('combobox', { name: de.permResource, exact: true })
    .selectOption({ label: 'Bus · sportbus' })
  await page.getByRole('combobox', { name: de.permSubject }).selectOption({ label: 'Team' })
  await page.getByText(de.permAddGrant).press('Enter')
  const remove = page.getByRole('button', { name: new RegExp(de.permRemoveGrant) })
  await expect(remove).toBeEnabled()
  const other = await browser.newPage({
    ignoreHTTPSErrors: true,
    baseURL: new URL(page.url()).origin,
    viewport: { width: 360, height: 720 },
  })
  try {
    await other.goto('/')
    await other.getByText(de.login).click()
    await other.getByRole('link', { name: 'caretaker' }).click()
    await other.getByText(de.myResources).click()
    await other.getByRole('link', { name: 'Bus' }).click()
    await expect(other.getByLabel(de.state)).toHaveCount(0)
    await other.getByLabel(de.override).selectOption('Europe/Berlin')
    await other.getByText(de.save).click()
    await expect(other.locator('strong')).toHaveText('Europe/Berlin')
    expect((await other.request.get('/resources/studio')).status()).toBe(403)
    await page.reload()
    await page.getByText(de.permissions).tap()
    await expect(page.getByText(new RegExp(`${de.permViaGroup} Team`))).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
    await page.screenshot({ path: test.info().outputPath('permissions.png'), fullPage: true })
    await remove.click()
    await expect(remove).toHaveCount(0)
    expect((await other.reload())?.status()).toBe(403)
  } finally {
    await other.close()
  }
})
