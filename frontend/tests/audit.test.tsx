import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { Audit } from '../src/Audit'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const empty = {
  timezone: 'Europe/Berlin',
  actors: [],
  actions: [],
  entities: [],
  entries: [],
  more: false,
}
const entry = {
  occurred: Date.parse('2026-06-10T10:00:00Z') / 1000,
  category: 'permission',
  action: 'permission.grant',
  actor: 'Anna',
  owner: null,
  entity: { id: 'u2', kind: 'user', label: 'Ben' },
  changes: [
    { key: 'role', value: 'booker' },
    { key: 'operation', value: 'add' },
  ],
}
const view = {
  timezone: 'Europe/Berlin',
  actors: [{ id: 'u1', label: 'Anna' }],
  actions: ['permission.grant', 'future.action'],
  entities: [
    { id: 'organization', kind: 'organization', label: 'organization' },
    { id: 'u2', kind: 'user', label: 'Ben' },
  ],
  entries: [
    entry,
    {
      ...entry,
      category: 'booking',
      action: 'created',
      actor: null,
      owner: 'Cem',
      entity: { id: 'b1', kind: 'booking', label: 'Sportbus' },
      changes: [
        { key: 'reason', value: 'add' },
        { key: 'future', value: 'raw' },
      ],
    },
    {
      ...entry,
      category: 'booking',
      action: 'future.action',
      actor: 'Anna',
      owner: null,
      entity: null,
      changes: [],
    },
    {
      ...entry,
      category: 'configuration',
      action: 'configure',
      entity: { id: 'organization', kind: 'organization', label: 'organization' },
      changes: [],
    },
  ],
  more: true,
}

function open(id?: string) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Audit id={id} />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Änderungsprotokoll' }))
}
const asked = (call: number) =>
  Object.fromEntries(new URL((transport.mock.calls[call][0] as Request).url).searchParams)
const rows = async () =>
  within(await screen.findByRole('list', { name: 'Protokolleinträge' })).getAllByRole('listitem')
const choose = (name: string, value: string) =>
  fireEvent.change(screen.getByLabelText(name), { target: { value } })
const selected = (name: string) => (screen.getByLabelText(name) as HTMLSelectElement).value
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

afterEach(() => {
  cleanup()
  transport.mockReset()
})

test('reads nothing until opened and drops entries once access fails', async () => {
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'denied' }, { status: 403 }))
    .mockResolvedValueOnce(Response.json(empty))
  open('r1')
  screen.getByRole('status')
  expect((await screen.findByRole('alert')).textContent).toContain('nicht verfügbar')
  expect(screen.queryByRole('form')).toBeNull()
  press('Erneut laden')
  await screen.findByText('Keine Einträge.')
  expect(asked(1)).toEqual({ resource_id: 'r1', offset: '0' })
  press('Änderungsprotokoll')
  expect(screen.queryByText('Keine Einträge.')).toBeNull()
})

test('distinguishes actor and owner and translates only coded values', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  const [grant, booking, unknown, organization] = await rows()
  expect(asked(0)).toEqual({ offset: '0' })
  for (const shown of [
    'Ressourcenrecht geändert',
    'Ausgeführt von: Anna',
    'Benutzerkonto: Ben',
    'Rolle: Buchen',
    'Vorgang: hinzugefügt',
  ])
    expect(grant.textContent).toContain(shown)
  expect(grant.textContent).toContain('10.06.2026, 12:00:00')
  expect(grant.textContent).not.toContain('Gebucht für')
  expect(booking.textContent).toContain('Ausgeführt von: Nicht mehr zugeordnet')
  expect(booking.textContent).toContain('Gebucht für: Cem')
  expect(booking.textContent).toContain('Buchung: Sportbus')
  expect(booking.textContent).toContain('Begründung: add')
  expect(booking.textContent).toContain('future: raw')
  expect(unknown.textContent).toContain('future.action')
  expect(unknown.textContent).toContain('Gebucht für: Nicht mehr zugeordnet')
  expect(within(unknown).queryByRole('button')).toBeNull()
  expect(organization.textContent).toContain('Organisation')
  expect(within(organization).queryByRole('button')).toBeNull()
})

test('filters, pages and resets through the server', async () => {
  transport.mockImplementation(async () => Response.json(view))
  open()
  await rows()
  choose('Bereich', 'permission')
  choose('Aktion', 'permission.grant')
  choose('Ausgeführt von', 'u1')
  choose('Betroffenes Objekt', 'u2')
  choose('Von', '2026-06-01')
  choose('Bis', '2026-06-30')
  press('Filtern')
  await rows()
  const filters = {
    category: 'permission',
    action: 'permission.grant',
    actor: 'u1',
    entity: 'u2',
    since: '2026-06-01',
    until: '2026-06-30',
  }
  expect(asked(1)).toEqual({ ...filters, offset: '0' })
  expect(selected('Betroffenes Objekt')).toBe('u2')
  press('Ältere Einträge')
  await rows()
  expect(asked(2)).toEqual({ ...filters, offset: '50' })
  press('Neuere Einträge')
  await rows()
  press('Filter zurücksetzen')
  await rows()
  expect(asked(transport.mock.calls.length - 1)).toEqual({ offset: '0' })
  expect(selected('Betroffenes Objekt')).toBe('')
})

test('narrows to a booking that the filter list does not offer', async () => {
  transport.mockImplementation(async () => Response.json(view))
  open()
  const [, booking] = await rows()
  fireEvent.click(within(booking).getByRole('button', { name: 'Nur dieses Objekt' }))
  await rows()
  expect(asked(1)).toEqual({ entity: 'b1', offset: '0' })
  expect(selected('Betroffenes Objekt')).toBe('b1')
})
