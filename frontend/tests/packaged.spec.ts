import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

const origin = process.env.BASE_URL ?? 'http://127.0.0.1:8000'

test('packaged start page handles refresh, keyboard retry and server-owned routes', async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 360, height: 720 })
  await page.goto(origin)
  await expect(page.getByRole('status')).toContainText('Verfügbar')
  await page.goto(`${origin}/status`)
  await page.reload()
  await expect(page.getByRole('status')).toContainText('Verfügbar')
  await page.route(
    '**/api/v1/status',
    (route) => route.fulfill({ status: 503, json: { status: 'unhealthy' } }),
    { times: 1 },
  )
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Erneut prüfen' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('status')).toContainText('Nicht verfügbar')
  await expect(page.getByRole('button')).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('status')).toContainText('Verfügbar')
  await page.getByRole('link', { name: 'Datenschutz' }).click()
  await expect(page.getByText(/keine Anmeldung/)).toBeVisible()
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  const health = await request.get(`${origin}/healthz`)
  expect(health.status()).toBe(200)
  expect(await health.json()).toEqual({ status: 'healthy' })
  for (const path of [
    '/prototype',
    '/prototype/index.html',
    '/prototype/main.tsx',
    '/api/v1/missing',
    '/admin/callback',
    '/admin/backchannel-logout',
    '/assets/missing.js',
  ]) {
    expect((await request.get(origin + path)).status()).toBe(404)
  }
})
