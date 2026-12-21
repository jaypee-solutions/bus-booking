import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { de } from '../src/de'
import { History } from '../src/History'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})

const field = (id: string, kind: string, choices: string[] = [], required = false) => ({
  id,
  label: `Extra ${id}`,
  kind,
  choices,
  required,
  personal: false,
  visibility: 'restricted',
  minimum: null,
  maximum: null,
  version: 2,
  inherited: false,
  approved: false,
})
const fields = [
  field('text', 'text'),
  field('multi', 'multiline'),
  field('num', 'number'),
  field('flag', 'checkbox'),
  field('pick', 'dropdown', ['A', 'B']),
]
const interval = {
  start_date: '27.03.2027',
  end_date: '27.03.2027',
  start_time: '10:00',
  end_time: '11:00',
  all_day: false,
  open_end: false,
}
const booking = {
  id: 'b1',
  version: 3,
  start_utc: 1806138000,
  end_utc: 1806141600,
  timezone: 'Europe/Berlin',
  kind: 'timed',
  purpose: 'Ausflug',
  group_id: 'g1' as string | null,
  group: 'Turnen' as string | null,
  owner_id: 'u1' as string | null,
  owner: null as string | null,
  cancelled: false,
  cancel_reason: null as string | null,
  editable: true,
  reason_required: false,
  interval,
  fields,
  values: { text: 'Kim', num: 3, flag: true } as Record<string, unknown>,
}
const page = {
  draft_scope: 'u1',
  timezone: 'Europe/Berlin',
  manager: false,
  state: 'active',
  fields: [] as object[],
  groups: {
    enabled: true,
    default_id: 'g1',
    groups: [
      { id: 'g1', name: 'Turnen' },
      { id: 'g2', name: 'Tennis' },
    ],
  },
  owners: [] as object[],
  bookings: [booking] as object[],
}
const manager = {
  ...page,
  manager: true,
  fields: [field('consent', 'checkbox', [], true), field('opt', 'checkbox'), field('note', 'text')],
  owners: [
    { id: 'u2', label: 'Alex', group_ids: ['g2'], default_id: 'g2' },
    { id: 'u3', label: 'Robin', group_ids: ['g1', 'g2'], default_id: 'g1' },
  ],
  bookings: [] as object[],
}
const bus = { id: 'bus', name: 'Sportbus', manager: false, state: 'active' }

const json = (body: unknown, status = 200) => Response.json(body as object, { status })
const writes: { method: string; path: string; body: Record<string, unknown> }[] = []
let resources: Response | object = [bus]
let pages: Record<string, Response | object> = {}
let results: (Response | Error)[] = []

beforeEach(() => {
  const stored = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
    removeItem: (key: string) => stored.delete(key),
    key: (index: number) => [...stored.keys()][index] ?? null,
    get length() {
      return stored.size
    },
  })
  resources = [bus]
  pages = { bus: page }
  transport.mockImplementation(async (input) => {
    const request = input as Request
    const path = new URL(request.url).pathname
    if (request.method === 'GET') {
      const body = path.endsWith('/resources') ? resources : pages[path.split('/')[4]]
      return body instanceof Response ? body.clone() : json(body)
    }
    writes.push({ method: request.method, path, body: await request.json() })
    const result = results.shift() as Response | Error
    if (result instanceof Error) throw result
    return result
  })
})
afterEach(() => {
  cleanup()
  transport.mockReset()
  writes.length = 0
  results = []
})

function open() {
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      <History />
    </QueryClientProvider>,
  )
  return client
}
const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name })
const press = (name: string) => fireEvent.click(button(name))
const ready = (name: string) => screen.findByRole('button', { name })
const input = (label: string) => screen.getByLabelText<HTMLInputElement>(label)
const type = (label: string, value: string) => fireEvent.change(input(label), { target: { value } })
const check = (label: string) => fireEvent.click(input(label))
const edit = async () => fireEvent.click(await ready('Bearbeiten'))

test('lists one resource without a picker and saves an edit', async () => {
  results = [json(booking), json(booking)]
  open()
  await edit()
  expect(screen.queryByLabelText('Ressource')).toBeNull()
  screen.getByRole('heading', { name: 'Sportbus · Europe/Berlin' })
  expect(screen.queryByLabelText('Eigentümer')).toBeNull()
  expect(screen.queryByLabelText('Begründung')).toBeNull()
  press('Änderung speichern')
  await screen.findByText('Änderung gespeichert.')
  expect(writes[0]).toEqual({
    method: 'PUT',
    path: '/api/v1/resources/bus/bookings/b1',
    body: {
      version: 3,
      timezone: 'Europe/Berlin',
      interval: null,
      purpose: 'Ausflug',
      group_id: 'g1',
      owner_id: 'u1',
      values: { text: 'Kim', num: 3, flag: true },
      versions: { text: 2, multi: 2, num: 2, flag: 2, pick: 2 },
      reason: '',
    },
  })
  expect(screen.queryByRole('button', { name: 'Änderung speichern' })).toBeNull()

  press('Bearbeiten')
  expect(input(de.bookPurpose).value).toBe('Ausflug')
  type(de.bookStartDate, '28.03.2027')
  type(de.bookEndDate, '28.03.2027')
  type(de.bookStartTime, '12:00')
  type(de.bookEndTime, '13:00')
  check(de.bookOpenEnd)
  type(de.bookGroup, 'g2')
  type(de.bookPurpose, 'Turnier')
  type('Extra text', ' ')
  type('Extra multi', 'viele')
  type('Extra num', '4')
  check('Extra flag')
  type('Extra pick', 'B')
  press('Änderung speichern')
  await waitFor(() => expect(writes).toHaveLength(2))
  expect(writes[1].body).toMatchObject({
    interval: {
      start_date: '28.03.2027',
      start_time: '12:00',
      end_date: '28.03.2027',
      end_time: '',
      all_day: false,
      open_end: true,
    },
    group_id: 'g2',
    purpose: 'Turnier',
    values: { multi: 'viele', num: 4, flag: false, pick: 'B' },
  })
})

test('hides times for all-day edits and shows field errors until the input changes', async () => {
  results = [
    json(
      {
        detail: { start_date: 'future', text: 'invalid', purpose: 'invalid', group_id: 'invalid' },
      },
      422,
    ),
  ]
  open()
  await edit()
  check(de.bookAllDay)
  expect(screen.queryByLabelText(de.bookStartTime)).toBeNull()
  expect(screen.queryByLabelText(de.bookOpenEnd)).toBeNull()
  press('Änderung speichern')
  await screen.findByText(de.bookErrors.future)
  expect(screen.getByRole('alert').textContent).toBe(de.bookInvalid)
  expect(input(de.bookStartDate).getAttribute('aria-invalid')).toBe('true')
  expect(writes[0].body.interval).toEqual({
    ...interval,
    start_time: '',
    end_time: '',
    all_day: true,
  })
  type(de.bookStartDate, '1.4.')
  expect(screen.queryByText(de.bookErrors.future)).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('shows retained history with answers and offers no change where none is allowed', async () => {
  pages = {
    bus: {
      ...page,
      bookings: [
        {
          ...booking,
          editable: false,
          cancelled: true,
          cancel_reason: 'Krank',
          timezone: 'UTC',
          values: { text: 'Kim', flag: true },
        },
        { ...booking, id: 'b2', editable: false, group: null, values: { flag: false } },
      ],
    },
  }
  open()
  await screen.findByText('Storniert')
  screen.getByText('Stornierungsgrund: Krank')
  screen.getByRole('heading', { name: '27.03.2027, 09:00 – 27.03.2027, 10:00 (UTC)' })
  screen.getByRole('heading', { name: '27.03.2027, 10:00 – 27.03.2027, 11:00' })
  screen.getByText('Extra text: Kim')
  screen.getByText(`Extra flag: ${de.bookYes}`)
  screen.getByText(`Extra flag: ${de.bookNo}`)
  expect(screen.queryByText(/Extra multi/)).toBeNull()
  expect(screen.queryByText(/Eigentümer/)).toBeNull()
  expect(screen.queryByRole('button', { name: 'Bearbeiten' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Stornieren' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Buchung für andere anlegen' })).toBeNull()
})

test('switches between resources and drops history when access is lost', async () => {
  resources = [
    { ...bus, state: 'inactive' },
    { id: 'old', name: 'Anhänger', manager: true, state: 'archived' },
  ]
  pages = { bus: page, old: { ...manager, state: 'archived' } }
  const client = open()
  await screen.findByText('Ausflug')
  screen.getByRole('option', { name: 'Sportbus (inaktiv)' })
  type('Ressource', 'old')
  await screen.findByText('Noch keine Buchungen.')
  screen.getByRole('heading', { name: 'Anhänger (archiviert) · Europe/Berlin' })
  expect(screen.queryByRole('button', { name: 'Buchung für andere anlegen' })).toBeNull()
  type('Ressource', 'bus')
  await screen.findByText('Ausflug')
  pages = { bus: json({ detail: 'denied' }, 403) }
  await client.invalidateQueries()
  await screen.findByText('Buchungen nicht verfügbar.', { exact: false })
  expect(screen.queryByText('Ausflug')).toBeNull()
  pages = { bus: page }
  press(de.check)
  await screen.findByText('Ausflug')
  resources = []
  await client.invalidateQueries()
  await screen.findByText('Keine Ressourcen mit Buchungen verfügbar.')
})

test('offers a new login when the session expired and a retry on other failures', async () => {
  resources = json({ detail: 'expired' }, 401)
  const client = open()
  expect((await screen.findByRole('alert')).textContent).toBe(de.expired)
  expect(button(de.login).closest('form')?.getAttribute('action')).toBe('/login')
  resources = json({}, 500)
  await client.invalidateQueries()
  await ready(de.check)
  resources = [bus]
  press(de.check)
  await screen.findByText('Ausflug')
  pages = { bus: json({ detail: 'expired' }, 401) }
  await client.invalidateQueries()
  await ready(de.login)
  expect(screen.queryByText('Ausflug')).toBeNull()
})

test('cancels only after confirmation and keeps the dialog for a missing reason', async () => {
  pages = { bus: { ...page, bookings: [{ ...booking, reason_required: true }] } }
  results = [json({ detail: { reason: 'required' } }, 422), json(booking)]
  open()
  fireEvent.click(await ready('Stornieren'))
  press('Buchung behalten')
  expect(screen.queryByRole('button', { name: 'Stornierung bestätigen' })).toBeNull()
  expect(document.activeElement).toBe(button('Stornieren'))
  press('Stornieren')
  expect(input('Begründung').required).toBe(true)
  press('Stornierung bestätigen')
  await screen.findByText(de.bookErrors.required)
  expect(screen.getByRole('alert').textContent).toBe(de.bookInvalid)
  type('Begründung', 'Krank')
  expect(screen.queryByRole('alert')).toBeNull()
  press('Stornierung bestätigen')
  await screen.findByText('Buchung storniert.')
  expect(writes[1]).toEqual({
    method: 'POST',
    path: '/api/v1/resources/bus/bookings/b1/cancel',
    body: { version: 3, reason: 'Krank' },
  })
  expect(button('Stornieren').getAttribute('aria-expanded')).toBe('false')
})

const conflict = { start_utc: 1806138000, end_utc: 1806141600, kind: 'timed' }
const occupied = `${de.bookConflict}: 27.03.2027, 10:00 – 27.03.2027, 11:00`
const failed = 'Speichern nicht möglich. Bitte Zugriff und Verbindung prüfen.'

test.each([
  [json({ detail: 'expired' }, 401), de.expired],
  [json({ detail: 'denied' }, 403), 'Keine Berechtigung für diese Aktion.'],
  [json({ detail: 'missing' }, 404), 'Die Buchung ist nicht mehr vorhanden.'],
  [
    json({ detail: 'changed' }, 409),
    'Die Angaben wurden inzwischen geändert. Bitte erneut prüfen.',
  ],
  [
    json({ detail: 'expired' }, 409),
    'Die Buchung hat bereits begonnen und kann nicht mehr geändert werden.',
  ],
  [json({ detail: 'cancelled' }, 409), 'Die Buchung wurde bereits storniert.'],
  [json({ detail: 'archived' }, 409), 'Die Ressource ist archiviert.'],
  [json({ detail: 'duplicate' }, 409), de.bookDuplicate],
  [json({ detail: { ...conflict, group: 'Tennis' } }, 409), `${occupied} · Tennis`],
  [json({ detail: { ...conflict, group: null } }, 409), occupied],
  [json({ detail: 'other' }, 409), failed],
  [json({ detail: [{ msg: 'x' }] }, 422), failed],
  [json({}, 500), failed],
  [new TypeError('offline'), failed],
])('explains a rejected write (%#)', async (result, message) => {
  results = [result]
  open()
  fireEvent.click(await ready('Stornieren'))
  press('Stornierung bestätigen')
  expect((await screen.findByRole('alert')).textContent).toBe(message)
})

test('creates for a verified owner or nobody and keeps the request id for retries', async () => {
  pages = { bus: manager }
  results = [
    new TypeError('offline'),
    json({ detail: { consent: 'required', owner_id: 'invalid', reason: 'required' } }, 422),
    json(booking, 201),
  ]
  open()
  fireEvent.click(await ready('Buchung für andere anlegen'))
  expect(input('Eigentümer').value).toBe('')
  expect(input(de.bookGroup).value).toBe('')
  type('Eigentümer', 'u2')
  expect(input(de.bookGroup).value).toBe('g2')
  // Alex only belongs to Tennis, so Turnen is not offered.
  expect(screen.queryByRole('option', { name: 'Turnen' })).toBeNull()
  type('Eigentümer', 'u3')
  expect(input(de.bookGroup).value).toBe('g2')
  type('Eigentümer', 'u2')
  type('Eigentümer', '')
  expect(input(de.bookGroup).value).toBe('g2')
  type(de.bookGroup, '')
  type(de.bookGroup, 'g1')
  type('Eigentümer', 'u2')
  expect(input(de.bookGroup).value).toBe('g2')
  type('Eigentümer', '')
  type(de.bookStartDate, '01.04.')
  type(de.bookStartTime, '10:00')
  type(de.bookEndTime, '11:00')
  type(de.bookPurpose, 'Fahrt')
  press('Buchung anlegen')
  expect((await screen.findByRole('alert')).textContent).toBe(failed)
  press('Buchung anlegen')
  await screen.findByText(de.bookErrors.invalid)
  expect(screen.getAllByText(de.bookErrors.required)).toHaveLength(2)
  type('Begründung', 'Nachtrag')
  press('Buchung anlegen')
  await screen.findByText('Buchung angelegt.')
  expect(writes[0]).toEqual({
    method: 'POST',
    path: '/api/v1/resources/bus/bookings/managed',
    body: {
      request_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
      timezone: 'Europe/Berlin',
      interval: {
        start_date: '01.04.',
        start_time: '10:00',
        end_date: '',
        end_time: '11:00',
        all_day: false,
        open_end: false,
      },
      purpose: 'Fahrt',
      group_id: 'g2',
      owner_id: null,
      // The untouched optional checkbox stays unanswered; the required one is sent as unchecked.
      values: { consent: false },
      versions: { consent: 2, opt: 2, note: 2 },
      reason: '',
    },
  })
  expect(writes[1].body.request_id).toBe(writes[0].body.request_id)
  expect(writes[2].body.request_id).not.toBe(writes[0].body.request_id)
  press('Buchung für andere anlegen')
  expect(input(de.bookPurpose).value).toBe('')
})

test('lets a manager keep history, reassign ownership and release it', async () => {
  const gone = {
    ...booking,
    owner_id: 'gone',
    owner: 'Sam',
    group_id: 'old',
    group: 'Ski',
    reason_required: true,
  }
  pages = { bus: { ...manager, bookings: [gone] } }
  results = [json(gone), json(gone)]
  open()
  await screen.findByText('Eigentümer: Sam')
  await edit()
  expect(input('Eigentümer').value).toBe('gone')
  expect(input(de.bookGroup).value).toBe('old')
  screen.getByRole('option', { name: 'Ski (bisherige Gruppe)' })
  expect(input('Begründung').required).toBe(true)
  type('Begründung', 'Korrektur')
  press('Änderung speichern')
  await screen.findByText('Änderung gespeichert.')
  expect(writes[0].body).toMatchObject({ owner_id: 'gone', group_id: 'old', reason: 'Korrektur' })
  press('Bearbeiten')
  type('Eigentümer', 'u2')
  expect(input(de.bookGroup).value).toBe('g2')
  type('Eigentümer', '')
  press('Änderung speichern')
  await waitFor(() => expect(writes).toHaveLength(2))
  expect(writes[1].body).toMatchObject({ owner_id: null, group_id: 'g2' })
})

test('labels unnamed history by id and omits groups while they are disabled', async () => {
  const bare = { ...booking, owner_id: 'gone', group_id: 'old', group: null }
  pages = { bus: { ...manager, bookings: [bare, { ...booking, id: 'b2', owner_id: null }] } }
  const client = open()
  await screen.findByText('Eigentümer: Ohne Eigentümer', { selector: 'li:first-child p' })
  fireEvent.click(screen.getAllByRole('button', { name: 'Bearbeiten' })[0])
  screen.getByRole('option', { name: 'gone' })
  screen.getByRole('option', { name: 'old (bisherige Gruppe)' })
  results = [json(bare)]
  pages = {
    bus: {
      ...manager,
      groups: { enabled: false, default_id: null, groups: [] },
      bookings: [bare],
    },
  }
  await client.invalidateQueries()
  await waitFor(() => expect(screen.queryByLabelText(de.bookGroup)).toBeNull())
  press('Änderung speichern')
  await waitFor(() => expect(writes).toHaveLength(1))
  expect(writes[0].body.group_id).toBeNull()
})

test('restores an unsent edit, requires review and discards on demand', async () => {
  open()
  await edit()
  type(de.bookPurpose, 'Entwurf')
  cleanup()
  open()
  await screen.findByText('Ein nicht gespeicherter Entwurf wurde wiederhergestellt.')
  expect(input(de.bookPurpose).value).toBe('Entwurf')
  expect(button('Änderung speichern').disabled).toBe(true)
  type(de.bookPurpose, 'Entwurf 2')
  expect(button('Änderung speichern').disabled).toBe(true)
  check('Ich habe den Entwurf geprüft')
  expect(button('Änderung speichern').disabled).toBe(false)
  check('Ich habe den Entwurf geprüft')
  expect(button('Änderung speichern').disabled).toBe(true)
  press('Bearbeiten')
  expect(screen.queryByLabelText(de.bookPurpose)).toBeNull()
  press('Bearbeiten')
  press('Entwurf verwerfen')
  expect(screen.queryByLabelText(de.bookPurpose)).toBeNull()
  expect(document.activeElement).toBe(button('Bearbeiten'))
  press('Bearbeiten')
  expect(input(de.bookPurpose).value).toBe('Ausflug')
  expect(screen.queryByText(/wiederhergestellt/)).toBeNull()
  expect(writes).toEqual([])
})

test('refuses to submit a draft written against an older version', async () => {
  open()
  await edit()
  type(de.bookPurpose, 'Entwurf')
  cleanup()
  pages = { bus: { ...page, bookings: [{ ...booking, version: 4, purpose: 'Neu' }] } }
  open()
  expect((await screen.findByRole('alert')).textContent).toBe(
    'Die Angaben wurden seit dem Entwurf geändert. Bitte verwirf den Entwurf.',
  )
  expect(screen.queryByRole('button', { name: 'Änderung speichern' })).toBeNull()
  press('Entwurf verwerfen')
  press('Bearbeiten')
  expect(input(de.bookPurpose).value).toBe('Neu')
})
