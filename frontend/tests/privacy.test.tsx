import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Privacy } from '../src/Privacy'

const transport = vi.hoisted(() => {
  const request = vi.fn<(request: Request) => Promise<Response>>()
  vi.stubGlobal('fetch', request)
  return request
})

const policy = {
  version: 1,
  booking_years: 3,
  audit_years: 3,
  authentication_days: 90,
  invitation_days: 30,
  marker_days: 60,
  notification_days: 45,
}
const member = {
  id: 'u1',
  name: 'Erika',
  note: '',
  email: 'erika@example.org',
  pending: false,
  enabled: true,
  admin: true,
  version: 1,
}
const guest = { ...member, id: 'u2', name: '', email: null, pending: true, admin: false }
const contact = {
  key: 'mail',
  resource: 'Bus',
  kind: 'contact',
  text: 'erika@example.org',
  url: null,
  matched: true,
}
const link = {
  key: 'link',
  resource: 'Halle',
  kind: 'link',
  text: '',
  url: 'https://example.org/plan',
  matched: false,
}
const preview = {
  user_id: 'u1',
  label: 'Erika · erika@example.org',
  version: 4,
  pending: false,
  slots: [{ resource: 'Bus', start_utc: 1_800_000_000, end_utc: 1_800_003_600 }],
  bookings: 2,
  invitations: 0,
  grants: 1,
  notifications: 3,
  recipients: 1,
  contacts: [contact, { ...contact, resource: 'Halle' }, link],
}
const retention = 'GET /api/v1/privacy/retention'
const save = 'PUT /api/v1/privacy/retention'
const users = 'GET /api/v1/users'
const review = 'GET /api/v1/privacy/erasure/u1'
const erase = 'POST /api/v1/privacy/erasure/u1'

type Reply = () => Response | Promise<Response>
let routes: Record<string, Reply>
let sent: { route: string; body: unknown }[]

const json =
  (body: unknown, status = 200): Reply =>
  () =>
    Response.json(body, { status })
const done: Reply = () => new Response(null, { status: 204 })
const offline: Reply = () => Promise.reject(new TypeError('offline'))

beforeEach(() => {
  routes = {
    [retention]: json(policy),
    [users]: json([member, guest]),
    [review]: json(preview),
  }
  sent = []
  transport.mockImplementation(async (request) => {
    const route = `${request.method} ${new URL(request.url).pathname}`
    if (request.method !== 'GET') sent.push({ route, body: await request.json() })
    const reply = routes[route]
    if (!reply) throw new Error(`unexpected ${route}`)
    return reply()
  })
})
afterEach(() => {
  cleanup()
  transport.mockReset()
  vi.restoreAllMocks()
})

function open() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Privacy />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Datenschutz' }))
}

const field = (name: RegExp | string) => screen.getByLabelText<HTMLInputElement>(name)
const eraseButton = () =>
  screen.getByRole<HTMLButtonElement>('button', { name: 'Daten endgültig löschen' })
async function select(id = 'u1') {
  const account = await screen.findByLabelText('Konto')
  await screen.findByRole('option', { name: /Erika/ })
  fireEvent.change(account, { target: { value: id } })
}
function confirmAll() {
  fireEvent.click(field('Ich habe die Identität der anfragenden Person verifiziert.'))
  fireEvent.click(field('Ich habe alle Kontaktangaben geprüft.'))
  fireEvent.change(field('Zur Bestätigung LÖSCHEN eingeben'), { target: { value: 'LÖSCHEN' } })
}

test('loads only while open', async () => {
  open()
  await screen.findByLabelText(/Buchungsdaten/)
  screen.getByText(/45 Tage/)
  fireEvent.click(screen.getByRole('button', { name: 'Datenschutz' }))
  expect(screen.queryByLabelText('Konto')).toBeNull()
})

test('saves retention and asks before shortening a clock', async () => {
  routes[save] = done
  open()
  const years = await screen.findByLabelText(/Buchungsdaten/)
  const submit = () => fireEvent.click(screen.getByRole('button', { name: 'Fristen speichern' }))
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  fireEvent.change(years, { target: { value: '2' } })
  submit()
  expect(sent).toEqual([])
  routes[retention] = json({ ...policy, version: 2, booking_years: 2 })
  submit()
  await screen.findByText('Fristen gespeichert.')
  expect(confirm).toHaveBeenCalledTimes(2)
  const { notification_days, ...editable } = policy
  expect(sent).toEqual([{ route: save, body: { ...editable, booking_years: 2 } }])
  await waitFor(() => expect(field(/Buchungsdaten/).value).toBe('2'))
  fireEvent.change(field(/Einladungen \(Tage\)/), { target: { value: '31' } })
  submit()
  await waitFor(() => expect(sent).toHaveLength(2))
  expect(confirm).toHaveBeenCalledTimes(2)
})

test.each([
  // a concurrent change reloads the settings
  ['changed', json({ detail: 'changed' }, 409), /zwischenzeitlich geändert/],
  // schema violations carry a list instead of a code
  ['invalid', json({ detail: [] }, 422), 'Die Eingaben sind ungültig.'],
  ['server failure', json({}, 500), 'Die Anfrage ist fehlgeschlagen.'],
  ['no connection', offline, 'Die Anfrage ist fehlgeschlagen.'],
])('explains a rejected retention change: %s', async (_, reply, message) => {
  routes[save] = reply
  open()
  fireEvent.click(await screen.findByRole('button', { name: 'Fristen speichern' }))
  await screen.findByText(message)
})

test('offers to reload when settings or accounts are unavailable', async () => {
  routes[retention] = json({ detail: 'denied' }, 403)
  routes[users] = json({ detail: 'expired' }, 401)
  open()
  await screen.findByText(/Kein Zugriff/)
  await screen.findByText(/Sitzung ist abgelaufen/)
  routes[retention] = json(policy)
  routes[users] = json([member])
  for (const button of screen.getAllByRole('button', { name: 'Erneut laden' }))
    fireEvent.click(button)
  await screen.findByLabelText(/Buchungsdaten/)
  await screen.findByRole('option', { name: 'Erika · erika@example.org · Administrator' })
})

test('previews consequences and erases only after explicit confirmation', async () => {
  routes[erase] = done
  open()
  await screen.findByRole('option', { name: 'u2 · Einladung offen' })
  await select()
  await screen.findByRole('heading', { name: 'Betroffene Daten: Erika · erika@example.org' })
  screen.getByText('Buchungen zu anonymisieren: 2')
  screen.getByText(/^Bus: .*2027/)
  screen.getByText(/nicht rückgängig/)
  const reauth = screen.getByRole('button', { name: 'Erneut anmelden' }).closest('form')
  expect(reauth?.getAttribute('action')).toBe('/admin/reauthenticate')
  expect(reauth?.getAttribute('method')).toBe('post')

  const shared = field(/^Eintrag entfernen: Bus \(Kontakt\), Halle \(Kontakt\)/)
  const plan = field(/^Eintrag entfernen: Halle \(Link\)/)
  expect([shared.checked, plan.checked]).toEqual([true, false])
  fireEvent.click(shared)
  fireEvent.click(plan)
  expect(shared.checked).toBe(false)

  fireEvent.change(field('Zur Bestätigung LÖSCHEN eingeben'), { target: { value: 'löschen' } })
  fireEvent.click(field('Ich habe die Identität der anfragenden Person verifiziert.'))
  fireEvent.click(field('Ich habe alle Kontaktangaben geprüft.'))
  expect(eraseButton().disabled).toBe(true)
  fireEvent.change(field('Zur Bestätigung LÖSCHEN eingeben'), { target: { value: 'LÖSCHEN' } })

  routes[users] = json([guest])
  fireEvent.click(eraseButton())
  await screen.findByText('Die personenbezogenen Daten wurden gelöscht.')
  expect(sent).toEqual([
    {
      route: erase,
      body: {
        version: 4,
        identity_verified: true,
        contacts_reviewed: true,
        remove_contacts: ['link'],
      },
    },
  ])
  await waitFor(() => expect(screen.queryByRole('option', { name: /Erika/ })).toBeNull())
  expect(screen.queryByRole('button', { name: 'Daten endgültig löschen' })).toBeNull()
  expect(transport.mock.calls.filter(([request]) => request.url.endsWith('/u1'))).toHaveLength(2)
})

test.each([
  // stale proof of identity
  [403, 'proof', /frische Anmeldung ist erforderlich/],
  // the preview no longer matches
  [409, 'changed', /zwischenzeitlich geändert/],
  [409, 'last_admin', /letzte Administrator/],
])('requires a new confirmation after %i %s', async (status, detail, message) => {
  routes[erase] = json({ detail }, status)
  open()
  await select()
  await screen.findByRole('button', { name: 'Daten endgültig löschen' })
  confirmAll()
  fireEvent.click(eraseButton())
  await screen.findByText(message)
  await waitFor(() => expect(field('Zur Bestätigung LÖSCHEN eingeben').value).toBe(''))
  expect(eraseButton().disabled).toBe(true)
  expect(sent).toHaveLength(1)
  fireEvent.change(field('Konto'), { target: { value: '' } })
  expect(screen.queryByText(message)).toBeNull()
})

test('explains why an account cannot be previewed and retries', async () => {
  routes[review] = json({ detail: 'last_admin' }, 409)
  open()
  await select()
  await screen.findByText(/letzte Administrator/)
  routes[review] = json({ ...preview, pending: true, slots: [], contacts: [] })
  fireEvent.click(screen.getByRole('button', { name: 'Erneut laden' }))
  await screen.findByText('Offene Einladung, noch nie angemeldet.')
  screen.getByText('Keine künftigen Buchungen.')
  screen.getByText('Keine veröffentlichten Angaben vorhanden.')
})

test('reports an account that disappeared', async () => {
  routes[review] = json({ detail: 'missing' }, 404)
  open()
  await select()
  await screen.findByText('Dieses Konto ist nicht mehr vorhanden.')
})
