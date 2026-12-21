import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  type BoundFunctions,
  cleanup,
  fireEvent,
  type queries,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { Notifications } from '../src/Notifications'

function deferredResponse() {
  let resolve!: (response: Response) => void
  const promise = new Promise<Response>((finish) => {
    resolve = finish
  })
  return { promise, resolve }
}

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})

const organization = {
  version: 1,
  sender: 'bus@example.org',
  sender_name: 'Verein',
  managers: true,
  addresses: ['office@example.org'],
  history_days: 90,
}
const resources = [
  { id: 'r1', name: 'Sportbus', version: 0, override: null },
  { id: 'r2', name: 'Halle', version: 2, override: { managers: false, addresses: ['a@b.de'] } },
]
const settings = {
  admin: true,
  transport: true,
  senders: ['bus@example.org', 'info@example.org'],
  organization,
  resources,
}
const delivery = {
  id: 'd1',
  event: 'created',
  resource_id: 'r1',
  resource: 'Sportbus',
  start_utc: 1798023600,
  end_utc: 1798027200,
  timezone: 'Europe/Berlin',
  role: 'extra',
  recipient: 'office@example.org',
  status: 'failed',
  attempts: 3,
  error: 'connection',
  updated: 1797900000,
}
const security = {
  ...delivery,
  id: 'd2',
  event: 'suspend',
  resource_id: null,
  resource: null,
  start_utc: null,
  end_utc: null,
  timezone: null,
  role: 'user',
  recipient: null,
  status: 'sent',
  error: null,
}

type Reply = () => Response | Promise<Response>
const server: { settings: Reply; deliveries: Reply; write: Reply } = {
  settings: () => Response.json(settings),
  deliveries: () => Response.json([delivery, security]),
  write: () => new Response(null, { status: 204 }),
}
const defaults = { ...server }

function serve(overrides: Partial<typeof server> = {}) {
  Object.assign(server, overrides)
  transport.mockImplementation(async (input) => {
    const request = input as Request
    if (request.method !== 'GET') return server.write()
    return request.url.endsWith('/settings') ? server.settings() : server.deliveries()
  })
}
const writes = () =>
  transport.mock.calls.map(([input]) => input as Request).filter((item) => item.method !== 'GET')

async function open(id?: string) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Notifications id={id} />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Benachrichtigungen' }))
}
const form = async (name: string) => within(await screen.findByRole('group', { name }))
const save = (scope: BoundFunctions<typeof queries>) =>
  fireEvent.click(scope.getByRole('button', { name: 'Speichern' }))
const type = (element: HTMLElement, value: string) =>
  fireEvent.change(element, { target: { value } })

afterEach(() => {
  cleanup()
  transport.mockReset()
  Object.assign(server, defaults)
})

test('lets an administrator change organization defaults but no mandatory mail', async () => {
  serve()
  await open()
  screen.getByText('Benachrichtigungen werden geladen …')
  const defaultsForm = await form('Standard der Organisation')
  screen.getByText(/Pflichtnachrichten/)
  expect(screen.getAllByRole('checkbox', { name: /benachrichtigen|Eigene/ })).toHaveLength(4)
  expect(screen.queryByText(/kein E-Mail-Versand/)).toBeNull()
  for (const [input] of transport.mock.calls) expect((input as Request).cache).toBe('no-store')

  type(defaultsForm.getByLabelText('Absenderadresse'), 'info@example.org')
  type(defaultsForm.getByLabelText('Absendername'), ' Turnverein ')
  type(defaultsForm.getByLabelText(/Zusätzliche Empfänger \(/), 'a@example.org; b@example.org\n')
  fireEvent.click(defaultsForm.getByLabelText('Ressourcenverantwortliche benachrichtigen'))
  type(defaultsForm.getByLabelText(/Zustellverlauf/), '30')
  const updated = { ...organization, version: 2, sender_name: 'Turnverein' }
  server.settings = () => Response.json({ ...settings, organization: updated })
  const button = defaultsForm.getByRole('button', { name: 'Speichern' })
  button.focus()
  fireEvent.click(button)
  await defaultsForm.findByText('Gespeichert.')
  expect(document.activeElement).toBe(button)
  expect(writes()[0].method).toBe('PUT')
  expect(writes()[0].url).toMatch(/\/api\/v1\/notifications\/settings$/)
  expect(await writes()[0].json()).toEqual({
    version: 1,
    sender: 'info@example.org',
    sender_name: 'Turnverein',
    managers: false,
    addresses: ['a@example.org', 'b@example.org'],
    history_days: 30,
  })
  type(defaultsForm.getByLabelText('Absendername'), 'X')
  await waitFor(() => expect(defaultsForm.queryByText('Gespeichert.')).toBeNull())
})

test('rejects excessive input locally and explains server refusals', async () => {
  serve({
    settings: () =>
      Response.json({
        ...settings,
        transport: false,
        organization: { ...organization, sender: 'gone@example.org' },
      }),
  })
  await open()
  const defaultsForm = await form('Standard der Organisation')
  screen.getByText(/kein E-Mail-Versand/)
  const addresses = defaultsForm.getByLabelText(/Zusätzliche Empfänger \(/)
  const history = defaultsForm.getByLabelText(/Zustellverlauf/)
  const many = Array.from({ length: 21 }, (_, index) => `${index}@example.org`).join('\n')
  type(addresses, many)
  save(defaultsForm)
  defaultsForm.getByText('Höchstens 20 Adressen sind möglich.')
  type(addresses, '')
  for (const value of ['0', '1096', '1.5']) {
    type(history, value)
    save(defaultsForm)
    defaultsForm.getByText('Bitte eine ganze Zahl von 1 bis 1095 eingeben.')
  }
  expect(writes()).toHaveLength(0)
  type(history, '365')
  const refusals: [Reply, string][] = [
    [
      () => Response.json({ detail: 'changed' }, { status: 409 }),
      'Inzwischen geändert. Bitte die aktuellen Werte prüfen.',
    ],
    [
      () => Response.json({ detail: { sender: 'invalid' } }, { status: 422 }),
      'Diese Absenderadresse ist nicht erlaubt.',
    ],
    [
      () => Response.json({ detail: { addresses: 'invalid' } }, { status: 422 }),
      'Mindestens eine Empfängeradresse ist ungültig.',
    ],
    [() => Response.json({ detail: [{}] }, { status: 422 }), 'Ungültige Eingabe.'],
    [
      () => Response.json({ detail: 'private' }, { status: 503 }),
      'Speichern fehlgeschlagen. Bitte Zugriff und Verbindung prüfen.',
    ],
    [
      () => Promise.reject(new TypeError('offline')),
      'Speichern fehlgeschlagen. Bitte Zugriff und Verbindung prüfen.',
    ],
  ]
  for (const [write, message] of refusals) {
    server.write = write
    save(defaultsForm)
    await waitFor(() => expect(defaultsForm.getByRole('alert').textContent).toBe(message))
    await waitFor(() =>
      expect(
        defaultsForm.getByRole('button', { name: 'Speichern' }).getAttribute('aria-disabled'),
      ).toBe('false'),
    )
  }
  expect(await writes()[0].json()).toMatchObject({ sender: null, addresses: [] })
})

test('limits a resource page to that resource, without organization settings', async () => {
  serve()
  await open('r1')
  const sportbus = await form('Sportbus')
  expect(screen.queryByRole('group', { name: 'Standard der Organisation' })).toBeNull()
  expect(screen.queryByRole('group', { name: 'Halle' })).toBeNull()
  expect(screen.getAllByRole('listitem')).toHaveLength(1)
  sportbus.getByText('Ohne eigene Empfänger gilt der Standard der Organisation.')

  fireEvent.click(sportbus.getByLabelText(/Eigene Empfänger/))
  const addresses = sportbus.getByLabelText(/Zusätzliche Empfänger \(/)
  type(addresses, 'x@y.de,'.repeat(21))
  save(sportbus)
  sportbus.getByText('Höchstens 20 Adressen sind möglich.')
  type(addresses, 'x@y.de')
  const held = deferredResponse()
  server.write = () => held.promise
  save(sportbus)
  await waitFor(() => expect(writes()).toHaveLength(1))
  save(sportbus)
  type(addresses, 'z@y.de')
  held.resolve(new Response(null, { status: 204 }))
  await sportbus.findByText('Gespeichert.')
  expect(writes()).toHaveLength(1)
  expect(writes()[0].url).toMatch(/\/api\/v1\/notifications\/resources\/r1\/settings$/)
  expect(await writes()[0].json()).toEqual({
    version: 0,
    override: { managers: true, addresses: ['x@y.de'] },
  })
})

test('returns a resource override to the organization default for a manager', async () => {
  serve({
    settings: () => Response.json({ ...settings, admin: false, senders: [], organization: null }),
    deliveries: () => Response.json([]),
  })
  await open()
  const hall = await form('Halle')
  expect(screen.queryByRole('group', { name: 'Standard der Organisation' })).toBeNull()
  screen.getByText('Keine Zustellungen vorhanden.')
  fireEvent.click(hall.getByLabelText(/Eigene Empfänger/))
  save(hall)
  await hall.findByText('Gespeichert.')
  expect(await writes()[0].json()).toEqual({ version: 2, override: null })
})

test('shows delivery status and queues a manual retry only for unsent mail', async () => {
  serve()
  await open()
  const failed = within(
    await screen.findByRole('listitem', { name: 'Buchung bestätigt · Zusätzlicher Empfänger' }),
  )
  failed.getByText('Status: Fehlgeschlagen')
  failed.getByText('Mailserver nicht erreichbar')
  failed.getByText('Empfänger: office@example.org')
  failed.getByText(/23\.12\.2026/)
  const sent = within(screen.getByRole('listitem', { name: 'Konto gesperrt · Betroffenes Konto' }))
  expect(sent.queryByRole('button')).toBeNull()
  expect(sent.queryByText(/Empfänger:/)).toBeNull()

  const held = deferredResponse()
  server.write = () => held.promise
  const resend = failed.getByRole('button', { name: 'Erneut senden' })
  fireEvent.click(resend)
  await waitFor(() => expect(writes()).toHaveLength(1))
  fireEvent.click(resend)
  server.deliveries = () => Response.json([{ ...delivery, status: 'pending', error: null }])
  held.resolve(new Response(null, { status: 204 }))
  await failed.findByText('Erneuter Versand vorgemerkt.')
  await failed.findByText('Status: Ausstehend')
  expect(failed.queryByRole('button')).toBeNull()
  expect(writes()).toHaveLength(1)
  expect(writes()[0].method).toBe('POST')
  expect(writes()[0].url).toMatch(/\/api\/v1\/notifications\/deliveries\/d1\/retry$/)
})

test('reports a retry that is no longer possible', async () => {
  serve({
    deliveries: () => Response.json([{ ...delivery, status: 'suppressed' }]),
    write: () => Response.json({ detail: 'denied' }, { status: 403 }),
  })
  await open()
  fireEvent.click(await screen.findByRole('button', { name: 'Erneut senden' }))
  await screen.findByText('Erneuter Versand nicht möglich. Bitte Zugriff und Verbindung prüfen.')
})

test.each(['settings', 'deliveries'] as const)(
  'removes private data when %s access is revoked and can reload',
  async (failing) => {
    serve()
    await open()
    await screen.findByText('Empfänger: office@example.org')
    server[failing] = () => Response.json({ detail: 'denied' }, { status: 403 })
    server.write = () => Response.json({ detail: 'denied' }, { status: 403 })
    fireEvent.click(screen.getByRole('button', { name: 'Erneut senden' }))
    await screen.findByText(/Benachrichtigungen nicht verfügbar/)
    expect(screen.queryByText('Empfänger: office@example.org')).toBeNull()
    expect(screen.queryByRole('group')).toBeNull()
    serve(defaults)
    fireEvent.click(screen.getByRole('button', { name: 'Erneut laden' }))
    await screen.findByText('Empfänger: office@example.org')
    fireEvent.click(screen.getByRole('button', { name: 'Benachrichtigungen' }))
    expect(screen.queryByText('Empfänger: office@example.org')).toBeNull()
  },
)
