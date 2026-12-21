import AxeBuilder from '@axe-core/playwright'
import { type Browser, expect, type Page, test } from '@playwright/test'
import { de } from '../src/de'

test.use({ hasTouch: true })

async function publishRoom(page: Page, browser: Browser) {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    baseURL: new URL(page.url()).origin,
    viewport: { width: 360, height: 720 },
  })
  try {
    const visitor = await context.newPage()
    expect((await visitor.request.get('/resources/studio')).status()).toBe(404)
    await page.getByRole('button', { name: de.pubTitle }).press('Enter')
    await expect(page.getByRole('radio', { name: de.pubVisibilities.private })).toBeChecked()
    const literal = '<b>West</b>'
    for (const [index, access, text] of [
      [1, 'public', literal],
      [2, 'authorized', 'Intern'],
      [3, 'owner', 'Schlüssel'],
    ] as const) {
      await page.getByRole('button', { name: de.pubAdd }).tap()
      const item = page.getByRole('group', { name: `${de.pubItem} ${index}` })
      await item.getByLabel(de.pubAccess).selectOption(access)
      await item.getByLabel(de.pubText).fill(text)
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
    await page.screenshot({ path: test.info().outputPath('publication.png'), fullPage: true })
    const save = page.getByRole('button', { name: de.pubSave })
    for (const state of ['occupancy', 'listed', 'private'] as const) {
      await page.getByRole('radio', { name: de.pubVisibilities[state], exact: true }).check()
      await save.press('Enter')
      await expect(page.getByText(de.saved, { exact: true })).toBeVisible()
      if (state === 'private') {
        expect((await visitor.reload())?.status()).toBe(404)
        break
      }
      await visitor.goto('/')
      await expect(visitor.getByText(literal)).toBeVisible()
      await expect(visitor.getByRole('searchbox')).toHaveCount(0)
      await visitor.getByRole('link', { name: 'Seminarraum' }).click()
      await expect(visitor.getByText(literal)).toBeVisible()
      await expect(visitor.getByText(/Intern|Schlüssel/)).toHaveCount(0)
      await expect(visitor.getByText(de.noOccupancy)).toHaveCount(state === 'occupancy' ? 1 : 0)
      expect(await visitor.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      expect((await new AxeBuilder({ page: visitor }).analyze()).violations).toEqual([])
      await visitor.screenshot({ path: test.info().outputPath(`${state}.png`), fullPage: true })
    }
    await page.getByRole('button', { name: de.pubTitle }).tap()
  } finally {
    await context.close()
  }
}

async function previewFields(page: Page) {
  const vehicle = page.getByRole('group', { name: de.templates.vehicle, exact: true })
  await vehicle.getByRole('button', { name: de.fields }).press('Enter')
  await vehicle.getByLabel(de.fieldLabel).fill('Fahrer')
  await vehicle.getByLabel(de.fieldRequired).check()
  await expect(vehicle.getByLabel(de.fieldPersonal)).toBeChecked()
  await expect(vehicle.getByLabel(de.fieldVisibility)).toHaveValue('restricted')
  await vehicle.getByRole('button', { name: de.fieldAdd }).tap()
  await expect(vehicle.getByRole('button', { name: `${de.fieldEdit}: Fahrer` })).toBeVisible()
  await page.getByRole('link', { name: 'Bus' }).tap()
  await page.getByRole('button', { name: de.fields }).click()
  await expect(page.getByText(de.fieldInherited)).toBeVisible()
  await expect(page.getByRole('button', { name: `${de.fieldEdit}: Fahrer` })).toHaveCount(0)
  const preview = page.getByRole('group', { name: de.fieldPreview })
  await preview.getByRole('button', { name: de.fieldPreviewSubmit }).press('Enter')
  await expect(preview.getByText(de.fieldPreviewErrors.required)).toBeVisible()
  await preview.getByLabel(/Fahrer/).fill('Beispiel')
  await preview.getByRole('button', { name: de.fieldPreviewSubmit }).tap()
  await expect(preview.getByText(de.fieldPreviewOk)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.screenshot({ path: test.info().outputPath('field-preview.png'), fullPage: true })
  await page.getByRole('link', { name: de.resources }).click()
  await page.getByRole('link', { name: 'Studio' }).tap()
  await page.getByRole('button', { name: de.fields }).click()
  await expect(preview).toBeVisible()
  await expect(preview.getByLabel(/Fahrer/)).toHaveCount(0)
  await page.getByLabel(de.fieldLabel).fill('Teilnehmende')
  await page.getByLabel(de.fieldKind).selectOption('number')
  await page.getByLabel(de.fieldVisibility).selectOption('public')
  await page.getByRole('button', { name: de.fieldAdd }).tap()
  await expect(page.getByText(de.fieldPending)).toBeVisible()
  await page.getByRole('button', { name: `${de.fieldApprove}: Teilnehmende` }).click()
  await expect(page.getByText(de.fieldApproved, { exact: true })).toBeVisible()
  await expect(preview.getByLabel(/Teilnehmende/)).toBeVisible()
  await page.getByRole('button', { name: de.fields }).click()
}

async function reserve(page: Page) {
  await page.getByRole('button', { name: de.book, exact: true }).press('Enter')
  const purpose = page.getByLabel(de.bookPurpose)
  const driver = page.getByLabel('Fahrer', { exact: true })
  const submit = page.getByRole('button', { name: de.bookSubmit })
  await page.getByLabel(de.bookStartDate).fill('10.06.95')
  await page.getByLabel(de.bookStartTime).fill('10:00')
  await purpose.fill('Training')
  await submit.press('Enter')
  await expect(page.getByText(de.bookErrors.required, { exact: true })).toBeVisible()
  await driver.fill('Robin')
  await submit.click()
  await expect(page.getByRole('status').filter({ hasText: de.bookConfirmed })).toContainText(
    de.bookOpenEnd,
  )
  await expect(page.getByText('Fahrer: Robin')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: de.book, exact: true }).click()
  await expect(page.getByText('Training', { exact: true })).toBeVisible()
  await page.getByLabel(de.bookStartDate).fill('10.06.2095')
  await page.getByLabel(de.bookStartTime).fill('11:00')
  await purpose.fill('Kurs')
  await driver.fill('Kim')
  await submit.press('Enter')
  const alert = page.getByRole('alert')
  await expect(alert).toContainText(de.bookConflict)
  await expect(alert).not.toContainText(/Training|Robin/)
  await expect(purpose).toHaveValue('Kurs')
  await expect(driver).toHaveValue('Kim')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.screenshot({ path: test.info().outputPath('booking.png'), fullPage: true })
  await page.reload()
  await page.getByRole('button', { name: de.book, exact: true }).click()
  await expect(purpose).toHaveValue('Kurs')
  await expect(submit).toBeDisabled()
  await page.getByText(de.review).press('Enter')
  await expect(submit).toBeEnabled()
  await page.getByText(de.discard).click()
  await expect(purpose).toHaveValue('')
}

async function manage(page: Page) {
  await page.goto('/bookings')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button('Bearbeiten').press('Enter')
  await page.getByLabel(de.bookPurpose).fill('Spiel')
  await button('Änderung speichern').press('Enter')
  await expect(page.getByText('Änderung gespeichert.')).toBeVisible()
  await button('Stornieren').click()
  await button('Stornierung bestätigen').press('Enter')
  await expect(page.getByText('Buchung storniert.')).toBeVisible()
  await button('Buchung für andere anlegen').click()
  await page.getByLabel(de.bookStartDate).fill('10.06.2095')
  await page.getByLabel(de.bookStartTime).fill('10:00')
  await page.getByLabel(de.bookPurpose).fill('Gastspiel')
  await page.getByLabel('Fahrer', { exact: true }).fill('Kim')
  await button('Buchung anlegen').press('Enter')
  await expect(page.getByText('Buchung angelegt.')).toBeVisible()
  await expect(page.getByText('Gastspiel')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.screenshot({ path: test.info().outputPath('history.png'), fullPage: true })
}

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
  await previewFields(page)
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
  await publishRoom(page, browser)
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
  await page.getByLabel(de.state).selectOption('active')
  await page.getByRole('button', { name: de.save }).tap()
  await expect(page.getByText(de.bookable)).toBeVisible()
  expect((await request.get('/resources/studio')).status()).toBe(404)
  expect((await page.request.get('/resources/unknown')).status()).toBe(404)
  await page.getByRole('link', { name: de.home }).click()
  await page.getByRole('button', { name: de.verify }).press('Enter')
  await page.getByRole('link', { name: 'operators' }).click()
  await page.getByText(de.permissions).tap()
  await page.getByLabel(de.permGroupName).fill('Team')
  await page.getByText(de.permCreateGroup).click()
  await page.getByLabel(`${de.permProviderGroup}: Team`).fill('caretaker')
  await page.getByRole('button', { name: new RegExp(de.permAddMapping) }).click()
  await expect(page.getByRole('button', { name: /caretaker · Team/ })).toBeEnabled()
  await page.getByRole('combobox', { name: de.permRole }).selectOption('manager')
  await page
    .getByRole('combobox', { name: de.permResource, exact: true })
    .selectOption({ label: 'Bus · sportbus' })
  await page.getByRole('combobox', { name: de.permSubject }).selectOption({ label: 'Team' })
  const grant = page.getByRole('button', { name: de.permAddGrant })
  await expect(grant).toBeEnabled()
  await grant.press('Enter')
  const remove = page.getByRole('button', { name: new RegExp(de.permRemoveGrant) })
  await expect(remove).toBeEnabled()
  const context = await browser.newContext({
    hasTouch: true,
    ignoreHTTPSErrors: true,
    baseURL: new URL(page.url()).origin,
    viewport: { width: 360, height: 720 },
  })
  try {
    const other = await context.newPage()
    await other.goto('/')
    await other.getByText(de.login).click()
    await other.getByRole('link', { name: 'caretaker' }).click()
    await other.getByText(de.myResources).click()
    await expect(other).toHaveURL(/\/resources\/sportbus$/)
    await expect(other.getByRole('button', { name: de.pubTitle })).toBeVisible()
    await expect(other.getByLabel(de.state)).toHaveCount(0)
    await other.getByLabel(de.override).selectOption('Europe/Berlin')
    await other.getByText(de.save).click()
    await expect(other.locator('strong')).toHaveText('Europe/Berlin')
    await reserve(other)
    await other.goto('/calendar')
    await expect(other.getByRole('button', { name: de.cvViews.agenda })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect(other.getByText('Fahrer: Robin')).toBeVisible()
    await other.getByLabel(de.calendarMine).click()
    await expect(other.getByLabel(de.calendarMine)).toBeChecked()
    await expect(other.getByLabel(de.calendarMine)).toBeEnabled()
    await other.reload()
    await expect(other.getByLabel(de.calendarMine)).toBeChecked()
    await other.getByRole('button', { name: de.cvViews.month }).press('Enter')
    await other.getByLabel(de.cvDate).fill('2095-06-10')
    await other.getByRole('button', { name: /^10\.06\.2095/ }).click()
    await expect(other.getByRole('button', { name: '10:00 – 11:00' })).toHaveCount(0)
    expect(await other.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    )
    expect((await new AxeBuilder({ page: other }).analyze()).violations).toEqual([])
    await other.screenshot({ path: test.info().outputPath('calendar.png'), fullPage: true })
    await other.getByRole('button', { name: '08:00 – 09:00' }).press('Enter')
    await expect(other.getByLabel(de.bookStartDate)).toHaveValue('10.06.2095')
    await expect(other.getByLabel(de.bookEndTime)).toHaveValue('09:00')
    await manage(other)
    await other.goto('/resources/sportbus')
    expect((await other.request.get('/resources/studio')).status()).toBe(404)
    await page.reload()
    await page.getByText(de.permissions).tap()
    await expect(page.getByText(new RegExp(`${de.permViaGroup} Team`))).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
    await page.screenshot({ path: test.info().outputPath('permissions.png'), fullPage: true })
    await remove.click()
    await expect(remove).toHaveCount(0)
    expect((await other.reload())?.status()).toBe(404)
  } finally {
    await context.close()
  }
})
