import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { StartPage } from '../src/StartPage'

// The generated client captures the transport when its module loads.
const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})

function openPage() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StartPage />
    </QueryClientProvider>,
  )
}

afterEach(() => {
  cleanup()
  transport.mockReset()
})

test('reports a storage outage, then lets the user check again', async () => {
  transport
    .mockResolvedValueOnce(Response.json({ status: 'unhealthy' }, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ status: 'healthy' }))
  openPage()
  expect(screen.getByRole('status').textContent).toContain('Wird geprüft')
  await screen.findByText('Nicht verfügbar')
  fireEvent.click(screen.getByRole('button', { name: 'Erneut prüfen' }))
  await screen.findByText('Verfügbar')
})

test('does not trust an unexpected response as proof of availability', async () => {
  transport.mockResolvedValue(Response.json({ status: 'healthy' }, { status: 503 }))
  openPage()
  await screen.findByText('Status unbekannt')
})

test('does not present a network failure as a confirmed outage', async () => {
  transport.mockRejectedValue(new TypeError('offline'))
  openPage()
  await screen.findByText('Status unbekannt')
})
