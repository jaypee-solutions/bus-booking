import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { de } from '../src/de'
import { SessionPanel } from '../src/SessionPanel'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
function openAccount(state: string, verified = false) {
  transport.mockResolvedValueOnce(Response.json({ state, verified }))
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      <SessionPanel />
    </QueryClientProvider>,
  )
  return client
}
afterEach(() => {
  cleanup()
  transport.mockReset()
})

test.each(['anonymous', 'expired'])('offers one sign-in for %s sessions', async (state) => {
  openAccount(state)
  await screen.findByRole('button', { name: 'Mit Pocket ID anmelden' })
  expect(Boolean(screen.queryByRole('alert'))).toBe(state === 'expired')
  expect(screen.queryByText('Abmelden')).toBeNull()
})

test('assigned users get resource navigation without policy administration', async () => {
  openAccount('assigned')
  expect((await screen.findByRole('link', { name: de.myResources })).getAttribute('href')).toBe(
    '/resources',
  )
  expect(screen.getByRole('link', { name: de.history }).getAttribute('href')).toBe('/bookings')
  vi.stubGlobal('localStorage', { length: 1, key: () => 'booking-draft:one', removeItem: vi.fn() })
  fireEvent.submit(screen.getByText(de.logout).closest('form') as HTMLFormElement)
  expect(localStorage.removeItem).toHaveBeenCalledWith('booking-draft:one')
  expect(screen.queryByText('Berechtigungen verwalten')).toBeNull()
})

test('removes administrator controls after revocation and hides a disabled provider', async () => {
  const client = openAccount('admin')
  await screen.findByText('Identität erneut bestätigen')
  screen.getByRole('button', { name: de.bookingGroups })
  transport.mockResolvedValueOnce(Response.json({ state: 'unassigned', verified: false }))
  await client.invalidateQueries()
  await screen.findByText(/Kein Zugriff/)
  expect(screen.queryByText('Identität erneut bestätigen')).toBeNull()
  expect(screen.queryByRole('button', { name: de.bookingGroups })).toBeNull()
  screen.getByText('Abmelden')
  transport.mockResolvedValueOnce(Response.json({ state: 'disabled', verified: false }))
  await client.invalidateQueries()
  await vi.waitFor(() => expect(screen.queryByText('Konto')).toBeNull())
})

test('does not keep showing privileged state on a failed refresh', async () => {
  const client = openAccount('admin', true)
  await screen.findByText('Identität bestätigt')
  transport.mockResolvedValueOnce(Response.json({}, { status: 503 }))
  await client.invalidateQueries()
  await screen.findByRole('alert')
  expect(screen.queryByText('Identität bestätigt')).toBeNull()
})
