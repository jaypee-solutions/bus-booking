import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { Discovery, ResourcePage } from '../src/Discovery'
import { de } from '../src/de'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const bus = { slug: 'bus', name: 'Bus' }
const info = {
  ...bus,
  timezone: 'Europe/Berlin',
  assigned: false,
  items: [
    { kind: 'location', text: '<b>West</b>', url: null },
    { kind: 'link', text: 'Plan', url: 'https://example.org/map' },
  ],
  occupancy: null,
}
function open(detail = false) {
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      {detail ? <ResourcePage slug="bus" /> : <Discovery />}
    </QueryClientProvider>,
  )
  return client
}
afterEach(() => {
  cleanup()
  transport.mockReset()
})

test('filters only visible names and drops stale listings on denial', async () => {
  transport
    .mockResolvedValueOnce(Response.json([bus, { name: 'Halle', slug: 'hall' }]))
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
    .mockResolvedValueOnce(Response.json([bus]))
    .mockResolvedValueOnce(Response.json(info))
  const client = open()
  const search = await screen.findByRole('searchbox')
  expect(screen.getByText('Halle').getAttribute('href')).toBe('/resources/hall')
  fireEvent.change(search, { target: { value: ' BUS ' } })
  expect(screen.queryByText('Halle')).toBeNull()
  fireEvent.change(search, { target: { value: 'West' } })
  screen.getByText(de.noMatches)
  await client.invalidateQueries()
  await screen.findByRole('alert')
  expect(screen.queryByRole('searchbox')).toBeNull()
  fireEvent.click(screen.getByText(de.check))
  await screen.findByText('<b>West</b>')
  expect(screen.getByText('Bus').getAttribute('href')).toBe('/resources/bus')
  expect(screen.getByText('Plan').getAttribute('rel')).toBe('noreferrer')
  expect(screen.queryByRole('searchbox')).toBeNull()
  expect(screen.queryByText(new RegExp(de.plan))).toBeNull()
})

test('shows upcoming occupancy in resource time and removes it when publication changes', async () => {
  transport
    .mockResolvedValueOnce(
      Response.json({
        ...info,
        occupancy: [
          {
            start_utc: 0,
            end_utc: 3600,
            group: 'Team',
            kind: 'timed',
            answers: [
              { label: 'Ort', value: 'West' },
              { label: 'A', value: true },
              { label: 'B', value: false },
            ],
          },
          { start_utc: 3600, end_utc: 7200, group: null, kind: 'timed', answers: [] },
          { start_utc: 7200, end_utc: 82800, group: null, kind: 'open', answers: [] },
        ],
      }),
    )
    .mockResolvedValueOnce(Response.json({ ...info, occupancy: [] }))
    .mockResolvedValueOnce(Response.json({}, { status: 404 }))
    .mockResolvedValueOnce(Response.json(info))
  const client = open(true)
  await screen.findByText(/01:00.*02:00 · Team/)
  screen.getByText('Ort: West')
  screen.getByText(`A: ${de.bookYes}`)
  screen.getByText(`B: ${de.bookNo}`)
  screen.getByText(/02:00.*03:00$/)
  screen.getByText(`01.01.1970, 03:00 – 01.01.1970 · ${de.bookOpenEnd}`)
  await client.invalidateQueries()
  await screen.findByText(de.noOccupancy)
  await client.invalidateQueries()
  await screen.findByRole('alert')
  expect(screen.queryByText('Bus')).toBeNull()
  expect(screen.queryByText('<b>West</b>')).toBeNull()
  fireEvent.click(screen.getByText(de.check))
  await screen.findByRole('heading', { name: 'Bus' })
})

test.each([false, true])(
  'shows authorized information alongside inventory when present: %s',
  async (present) => {
    transport
      .mockResolvedValueOnce(
        Response.json({ ...info, assigned: true, items: present ? info.items : [] }),
      )
      .mockResolvedValueOnce(
        Response.json({
          admin: false,
          organization: { language: 'de-DE', timezone: 'UTC' },
          resources: [
            {
              ...bus,
              id: 'b',
              state: 'active',
              effective_timezone: 'UTC',
              bookable: true,
              manageable: false,
              version: 1,
            },
          ],
          types: [],
          timezones: [],
        }),
      )
    open(true)
    await screen.findByText(de.myResources, { selector: 'h1' })
    expect(Boolean(screen.queryByText('<b>West</b>'))).toBe(present)
    expect(screen.queryByText(de.pubTitle)).toBeNull()
  },
)
