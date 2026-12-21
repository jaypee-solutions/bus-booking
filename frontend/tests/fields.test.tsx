import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { BookingFields } from '../src/BookingFields'
import { de } from '../src/de'
import type { components } from '../src/schema'

type View = components['schemas']['FieldView']
type Call = { method: string; path: string; search: string; body: unknown }

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const base: View = {
  id: '',
  version: 1,
  label: '',
  kind: 'text',
  required: false,
  personal: true,
  visibility: 'restricted',
  choices: [],
  minimum: null,
  maximum: null,
  inherited: false,
  approved: false,
}
const plate: View = {
  ...base,
  id: 'f1',
  label: 'Kennzeichen',
  required: true,
  minimum: 2,
  maximum: 10,
}
const note: View = {
  ...base,
  id: 'f2',
  label: 'Hinweis',
  kind: 'multiline',
  personal: false,
  visibility: 'administrative',
  maximum: 500,
}
const people: View = {
  ...base,
  id: 'f3',
  label: 'Personen',
  kind: 'number',
  required: true,
  visibility: 'public',
  minimum: 1,
}
const consent: View = {
  ...base,
  id: 'f4',
  label: 'Einverstanden',
  kind: 'checkbox',
  required: true,
}
const purpose: View = {
  ...base,
  id: 'f5',
  label: 'Zweck',
  kind: 'dropdown',
  visibility: 'public',
  choices: ['Training', 'Spiel'],
  inherited: true,
  approved: true,
}
const all = [plate, note, people, consent, purpose]
const done = () => new Response(null, { status: 204 })

let list: View[] = []
let calls: Call[] = []
let write: (call: Call) => Response | Promise<Response> = done

function serve(fields: View[], onWrite: typeof write = done) {
  list = fields
  calls = []
  write = onWrite
  transport.mockImplementation(async (input) => {
    const request = input as Request
    const url = new URL(request.url)
    const hasBody = request.method === 'POST' || request.method === 'PUT'
    const call = {
      method: request.method,
      path: url.pathname,
      search: url.search,
      body: hasBody ? await request.clone().json() : null,
    }
    calls.push(call)
    return request.method === 'GET' ? Response.json(list) : write(call)
  })
}
const writes = () => calls.filter((call) => call.method !== 'GET')

function open(scope: 'type' | 'resource' = 'resource') {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BookingFields scope={scope} id="r1" />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: de.fields }))
}
const group = (name: string) => screen.getByRole('group', { name })
const form = (name: string) => within(group(name))
const row = (label: string) => {
  const found = screen.getByText(label, { selector: 'strong' }).closest('li')
  if (!found) throw new Error(label)
  return found
}
async function loaded() {
  await screen.findByText(plate.label, { selector: 'strong' })
}

afterEach(() => {
  cleanup()
  transport.mockReset()
})

test('is closed until opened, loads lazily and shows every field with its attributes', async () => {
  serve(all)
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BookingFields scope="resource" id="r1" />
    </QueryClientProvider>,
  )
  const toggle = screen.getByRole('button', { name: de.fields })
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  expect(transport).not.toHaveBeenCalled()
  fireEvent.click(toggle)
  screen.getByText(de.fieldsLoading)
  await loaded()
  expect(toggle.getAttribute('aria-expanded')).toBe('true')
  expect(calls).toEqual([
    { method: 'GET', path: '/api/v1/fields/resource/r1', search: '', body: null },
  ])
  expect(row('Kennzeichen').textContent).toContain(
    'Text · Eingeschränkt · Pflichtfeld · Personenbezogen · Mindestlänge: 2 · Höchstlänge: 10',
  )
  expect(row('Hinweis').textContent).toContain(
    'Mehrzeiliger Text · Nur Verwaltung · Höchstlänge: 500',
  )
  expect(row('Personen').textContent).toContain(
    'Zahl · Öffentlich · Pflichtfeld · Personenbezogen · Minimum: 1',
  )
  expect(row('Zweck').textContent).toContain('Auswahlliste · Öffentlich · Personenbezogen')
  expect(row('Zweck').textContent).toContain('Training, Spiel')
  fireEvent.click(toggle)
  expect(screen.queryByText('Kennzeichen')).toBeNull()
})

test('drops data on a read error and recovers on retry', async () => {
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
    .mockResolvedValueOnce(Response.json([plate]))
  open()
  screen.getByText(de.fieldsLoading)
  fireEvent.click(await screen.findByRole('button', { name: de.check }))
  await loaded()
  expect(screen.queryByText(de.fieldsLoadError)).toBeNull()
})

test('an empty resource shows the empty state and still previews with no values', async () => {
  serve([])
  open()
  await screen.findByText(de.fieldNone)
  group(de.fieldAdd)
  fireEvent.click(
    within(group(de.fieldPreview)).getByRole('button', { name: de.fieldPreviewSubmit }),
  )
  await screen.findByText(de.fieldPreviewOk)
  expect((calls.at(-1) as Call).body).toEqual({ manager: false, values: {}, versions: {} })
})

test('type scope has no preview, approval or inherited controls beyond read-only text', async () => {
  serve([people, { ...plate, inherited: true }])
  open('type')
  await loaded()
  expect(screen.queryByRole('group', { name: de.fieldPreview })).toBeNull()
  expect(screen.queryByText(de.fieldApprove)).toBeNull()
  expect(calls[0].path).toBe('/api/v1/fields/type/r1')
})

test('creates a dropdown field with explicit empty bounds and resets the form', async () => {
  serve([plate], () => {
    list = [plate, { ...people, id: 'f9', label: 'Auswahl' }]
    return done()
  })
  open()
  await loaded()
  const create = form(de.fieldAdd)
  fireEvent.change(create.getByLabelText(de.fieldLabel), { target: { value: '  Auswahl ' } })
  fireEvent.change(create.getByLabelText(de.fieldKind), { target: { value: 'dropdown' } })
  fireEvent.change(create.getByLabelText(de.fieldChoices), {
    target: { value: ' Eins \n\n Zwei\n' },
  })
  expect(create.queryByLabelText(de.fieldBounds.length.minimum)).toBeNull()
  fireEvent.click(create.getByLabelText(de.fieldRequired))
  fireEvent.click(create.getByLabelText(de.fieldPersonal))
  fireEvent.change(create.getByLabelText(de.fieldVisibility), { target: { value: 'public' } })
  fireEvent.click(create.getByRole('button', { name: de.fieldAdd }))
  await screen.findByText(de.saved)
  expect(writes()).toEqual([
    {
      method: 'POST',
      path: '/api/v1/fields/resource/r1',
      search: '',
      body: {
        label: 'Auswahl',
        kind: 'dropdown',
        required: true,
        personal: false,
        visibility: 'public',
        choices: ['Eins', 'Zwei'],
        minimum: null,
        maximum: null,
      },
    },
  ])
  await screen.findByText('Auswahl', { selector: 'strong' })
  expect((form(de.fieldAdd).getByLabelText(de.fieldLabel) as HTMLInputElement).value).toBe('')
})

test('creates numeric and text fields with parsed bounds and no choices', async () => {
  serve([plate])
  open()
  await loaded()
  const first = form(de.fieldAdd)
  fireEvent.change(first.getByLabelText(de.fieldLabel), { target: { value: 'Gewicht' } })
  fireEvent.change(first.getByLabelText(de.fieldKind), { target: { value: 'number' } })
  fireEvent.change(first.getByLabelText(de.fieldBounds.number.minimum), {
    target: { value: '-1.5' },
  })
  fireEvent.click(first.getByRole('button', { name: de.fieldAdd }))
  await screen.findByText(de.saved)
  // a successful create remounts the form, so query it again
  const second = form(de.fieldAdd)
  fireEvent.change(second.getByLabelText(de.fieldLabel), { target: { value: 'Ort' } })
  fireEvent.change(second.getByLabelText(de.fieldBounds.length.maximum), {
    target: { value: '20' },
  })
  fireEvent.click(second.getByRole('button', { name: de.fieldAdd }))
  await waitFor(() => expect(writes()).toHaveLength(2))
  expect(writes().map((call) => call.body)).toEqual([
    {
      label: 'Gewicht',
      kind: 'number',
      required: false,
      personal: true,
      visibility: 'restricted',
      choices: [],
      minimum: -1.5,
      maximum: null,
    },
    {
      label: 'Ort',
      kind: 'text',
      required: false,
      personal: true,
      visibility: 'restricted',
      choices: [],
      minimum: null,
      maximum: 20,
    },
  ])
})

test.each([
  ['duplicate or stale', () => new Response(null, { status: 409 }), de.fieldWriteErrors.conflict],
  ['invalid', () => new Response(null, { status: 422 }), de.fieldWriteErrors.invalid],
  ['server error', () => new Response(null, { status: 500 }), de.fieldWriteErrors.failed],
  [
    'network failure',
    () => Promise.reject(new TypeError('offline')) as unknown as Response,
    de.fieldWriteErrors.failed,
  ],
])('keeps the typed input and reports a rejected create: %s', async (_name, reply, message) => {
  serve([plate], reply)
  open()
  await loaded()
  const create = form(de.fieldAdd)
  fireEvent.change(create.getByLabelText(de.fieldLabel), { target: { value: 'Kennzeichen' } })
  fireEvent.click(create.getByRole('button', { name: de.fieldAdd }))
  expect((await screen.findByRole('alert')).textContent).toBe(message)
  expect((create.getByLabelText(de.fieldLabel) as HTMLInputElement).value).toBe('Kennzeichen')
})

test('edits a field with its version and cancels without writing', async () => {
  serve([plate], () => {
    list = [{ ...plate, label: 'Nummernschild', version: 2, minimum: null }]
    return done()
  })
  open()
  await loaded()
  fireEvent.click(screen.getByRole('button', { name: `${de.fieldEdit}: Kennzeichen` }))
  fireEvent.click(screen.getByRole('button', { name: de.fieldCancel }))
  expect(writes()).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: `${de.fieldEdit}: Kennzeichen` }))
  const edit = form(`${de.fieldEdit}: Kennzeichen`)
  expect((edit.getByLabelText(de.fieldLabel) as HTMLInputElement).value).toBe('Kennzeichen')
  expect((edit.getByLabelText(de.fieldBounds.length.minimum) as HTMLInputElement).value).toBe('2')
  fireEvent.change(edit.getByLabelText(de.fieldLabel), { target: { value: 'Nummernschild' } })
  fireEvent.change(edit.getByLabelText(de.fieldBounds.length.minimum), { target: { value: '' } })
  fireEvent.click(edit.getByRole('button', { name: de.fieldSave }))
  await screen.findByText('Nummernschild', { selector: 'strong' })
  expect(writes()).toEqual([
    {
      method: 'PUT',
      path: '/api/v1/fields/resource/r1/f1',
      search: '',
      body: {
        label: 'Nummernschild',
        kind: 'text',
        required: true,
        personal: true,
        visibility: 'restricted',
        choices: [],
        minimum: null,
        maximum: 10,
        version: 1,
      },
    },
  ])
  expect(screen.queryByRole('group', { name: new RegExp(de.fieldEdit) })).toBeNull()
})

test('a stale edit closes the form and shows the reloaded values', async () => {
  serve([plate], () => {
    list = [{ ...plate, label: 'Neu', version: 5 }]
    return new Response(null, { status: 409 })
  })
  open()
  await loaded()
  fireEvent.click(screen.getByRole('button', { name: `${de.fieldEdit}: Kennzeichen` }))
  fireEvent.click(screen.getByRole('button', { name: de.fieldSave }))
  await screen.findByText('Neu', { selector: 'strong' })
  expect(screen.getByRole('alert').textContent).toBe(de.fieldWriteErrors.conflict)
  expect(screen.queryByRole('group', { name: new RegExp(de.fieldEdit) })).toBeNull()
})

test('deletes only after confirmation, sending the version', async () => {
  serve([plate], () => {
    list = []
    return done()
  })
  open()
  await loaded()
  fireEvent.click(screen.getByRole('button', { name: `${de.fieldDelete}: Kennzeichen` }))
  fireEvent.click(screen.getByRole('button', { name: de.fieldCancel }))
  expect(writes()).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: `${de.fieldDelete}: Kennzeichen` }))
  fireEvent.click(screen.getByRole('button', { name: `${de.fieldDeleteConfirm}: Kennzeichen` }))
  await screen.findByText(de.fieldNone)
  expect(writes()).toEqual([
    { method: 'DELETE', path: '/api/v1/fields/resource/r1/f1', search: '?version=1', body: null },
  ])
})

test('inherited fields are read-only but public ones can be approved and revoked', async () => {
  serve([people, purpose])
  open()
  await screen.findByText('Zweck', { selector: 'strong' })
  const inherited = row('Zweck')
  expect(inherited.getAttribute('data-inherited')).toBe('true')
  expect(inherited.textContent).toContain(de.fieldInherited)
  expect(
    within(inherited).queryByRole('button', {
      name: new RegExp(`${de.fieldEdit}|${de.fieldDelete}`),
    }),
  ).toBeNull()
  expect(row('Personen').getAttribute('data-inherited')).toBe('false')
  expect(within(row('Personen')).getByText(de.fieldPending)).toBeTruthy()
  fireEvent.click(within(inherited).getByRole('button', { name: `${de.fieldRevoke}: Zweck` }))
  await screen.findByText(de.saved)
  fireEvent.click(screen.getByRole('button', { name: `${de.fieldApprove}: Personen` }))
  await waitFor(() => expect(writes()).toHaveLength(2))
  expect(writes()).toEqual([
    {
      method: 'PUT',
      path: '/api/v1/resources/r1/field-approval/f5',
      search: '',
      body: { version: 1, approved: false },
    },
    {
      method: 'PUT',
      path: '/api/v1/resources/r1/field-approval/f3',
      search: '',
      body: { version: 1, approved: true },
    },
  ])
})

test('previews as booker without administrative fields and submits typed values', async () => {
  serve(all)
  open()
  await loaded()
  const preview = within(group(de.fieldPreview))
  expect(preview.queryByLabelText('Hinweis')).toBeNull()
  expect(preview.getAllByText(de.fieldRequired)).toHaveLength(3)
  fireEvent.change(preview.getByLabelText('Kennzeichen'), { target: { value: 'AB 1' } })
  fireEvent.change(preview.getByLabelText('Personen'), { target: { value: '3' } })
  fireEvent.click(preview.getByLabelText('Einverstanden'))
  fireEvent.change(preview.getByRole('combobox', { name: 'Zweck' }), {
    target: { value: 'Spiel' },
  })
  fireEvent.click(preview.getByRole('button', { name: de.fieldPreviewSubmit }))
  await screen.findByText(de.fieldPreviewOk)
  expect(calls.at(-1)).toEqual({
    method: 'POST',
    path: '/api/v1/resources/r1/field-preview',
    search: '',
    body: {
      manager: false,
      values: { f1: 'AB 1', f3: 3, f4: true, f5: 'Spiel' },
      versions: { f1: 1, f3: 1, f4: 1, f5: 1 },
    },
  })
  fireEvent.change(preview.getByLabelText('Kennzeichen'), { target: { value: 'x' } })
  expect(screen.queryByText(de.fieldPreviewOk)).toBeNull()
})

test('previews as manager with every field and omits blank optional values', async () => {
  serve(all)
  open()
  await loaded()
  const preview = within(group(de.fieldPreview))
  fireEvent.change(preview.getByLabelText(de.fieldPreviewRole), { target: { value: 'manager' } })
  fireEvent.change(preview.getByLabelText('Kennzeichen'), { target: { value: '   ' } })
  fireEvent.change(preview.getByLabelText('Hinweis'), { target: { value: 'a\nb' } })
  fireEvent.click(preview.getByRole('button', { name: de.fieldPreviewSubmit }))
  await screen.findByText(de.fieldPreviewOk)
  expect((calls.at(-1) as Call).body).toEqual({
    manager: true,
    values: { f2: 'a\nb', f4: false },
    versions: { f1: 1, f2: 1, f3: 1, f4: 1, f5: 1 },
  })
  fireEvent.change(preview.getByLabelText(de.fieldPreviewRole), { target: { value: 'booker' } })
  expect(screen.queryByText(de.fieldPreviewOk)).toBeNull()
  expect(preview.queryByLabelText('Hinweis')).toBeNull()
})

test('shows inline German feedback per field for rejected previews', async () => {
  serve(all, () =>
    Response.json({ detail: { f1: 'required', f3: 'invalid', gone: 'invalid' } }, { status: 422 }),
  )
  open()
  await loaded()
  const preview = within(group(de.fieldPreview))
  fireEvent.click(preview.getByRole('button', { name: de.fieldPreviewSubmit }))
  await screen.findByText(de.fieldPreviewInvalid)
  const plateInput = preview.getByLabelText('Kennzeichen')
  expect(plateInput.getAttribute('aria-invalid')).toBe('true')
  expect(preview.getByLabelText('Einverstanden').getAttribute('aria-invalid')).toBe('false')
  const described = document.getElementById(plateInput.getAttribute('aria-describedby') as string)
  expect(described?.textContent).toContain(de.fieldPreviewErrors.required)
  expect(preview.getByText(de.fieldPreviewErrors.invalid)).toBeTruthy()
  fireEvent.change(plateInput, { target: { value: 'AB' } })
  expect(screen.queryByText(de.fieldPreviewInvalid)).toBeNull()
})

test('a stale preview reloads the form, clears typed values and says so', async () => {
  serve(all, () => {
    list = [{ ...plate, version: 2 }, ...all.slice(1)]
    return new Response(null, { status: 409 })
  })
  open()
  await loaded()
  const preview = within(group(de.fieldPreview))
  fireEvent.change(preview.getByLabelText('Kennzeichen'), { target: { value: 'AB' } })
  fireEvent.click(preview.getByRole('button', { name: de.fieldPreviewSubmit }))
  await screen.findByText(de.fieldPreviewStale)
  await waitFor(() =>
    expect(
      (within(group(de.fieldPreview)).getByLabelText('Kennzeichen') as HTMLInputElement).value,
    ).toBe(''),
  )
  expect(screen.getByText(de.fieldPreviewStale)).toBeTruthy()
  fireEvent.change(screen.getByLabelText(de.fieldPreviewRole), { target: { value: 'manager' } })
  expect(screen.queryByText(de.fieldPreviewStale)).toBeNull()
})

test.each([
  ['unreadable validation detail', () => Response.json({ detail: 'x' }, { status: 422 })],
  ['server error', () => new Response(null, { status: 500 })],
  ['network failure', () => Promise.reject(new TypeError('offline')) as unknown as Response],
])('reports an unconfirmed preview without claiming success: %s', async (_name, reply) => {
  serve(all, reply)
  open()
  await loaded()
  fireEvent.click(
    within(group(de.fieldPreview)).getByRole('button', { name: de.fieldPreviewSubmit }),
  )
  await screen.findByText(de.fieldPreviewFailed)
  expect(screen.queryByText(de.fieldPreviewOk)).toBeNull()
})
