import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { de } from '../src/de'
import { PublicationEditor } from '../src/PublicationEditor'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const data = {
  version: 3,
  visibility: 'listed',
  owner_hours: 24,
  items: [
    { kind: 'location', access: 'public', text: 'Hauptstr. 1', url: null },
    { kind: 'link', access: 'authorized', text: 'Karte', url: 'https://example.org/karte' },
  ],
}
const empty = { version: 1, visibility: 'private', owner_hours: 0, items: [] }
const done = () => new Response(null, { status: 204 })

function mount() {
  const client = new QueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  render(
    <QueryClientProvider client={client}>
      <PublicationEditor id="r1" />
    </QueryClientProvider>,
  )
  return invalidate
}
async function open(view: object = data) {
  transport.mockResolvedValueOnce(Response.json(view))
  const invalidate = mount()
  fireEvent.click(screen.getByText(de.pubTitle))
  await screen.findByText(de.pubExplain)
  return invalidate
}
const item = (position: number) =>
  within(screen.getByRole('group', { name: `${de.pubItem} ${position}` }))
const hours = () => screen.getByRole('textbox', { name: de.pubHours }) as HTMLInputElement
const change = (element: HTMLElement, value: string) =>
  fireEvent.change(element, { target: { value } })
const save = () => fireEvent.click(screen.getByText(de.pubSave))
async function sent(call: number) {
  return (transport.mock.calls[call][0] as Request).json()
}
function confirm(answer: boolean) {
  return vi.spyOn(window, 'confirm').mockReturnValue(answer)
}
afterEach(() => {
  cleanup()
  transport.mockReset()
  vi.restoreAllMocks()
})

test('stays unmounted until opened, reports load failure, retries and collapses', async () => {
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
    .mockResolvedValueOnce(Response.json(empty))
  mount()
  expect(transport).not.toHaveBeenCalled()
  const toggle = screen.getByRole('button', { name: de.pubTitle })
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  fireEvent.click(toggle)
  screen.getByText(de.pubLoading)
  expect(toggle.getAttribute('aria-expanded')).toBe('true')
  fireEvent.click(await screen.findByText(de.check))
  await screen.findByText(de.pubNoItems)
  expect(transport).toHaveBeenCalledTimes(2)
  expect((transport.mock.calls[1][0] as Request).url).toContain('/api/v1/resources/r1/publication')
  expect(screen.getByRole('radio', { name: de.pubVisibilities.private })).toHaveProperty(
    'checked',
    true,
  )
  fireEvent.click(toggle)
  expect(screen.queryByText(de.pubNoItems)).toBeNull()
})

test('explains visibility, the public plan and the owner window and distinguishes private from authorized', async () => {
  await open()
  for (const hint of Object.values(de.pubVisibilityHints)) screen.getByText(hint)
  screen.getByText(de.pubHoursHint)
  screen.getByText(de.pubItemsHint)
  expect(screen.getByRole('radio', { name: de.pubVisibilities.listed })).toHaveProperty(
    'checked',
    true,
  )
  expect(hours().value).toBe('24')
  expect(item(1).getByRole('textbox', { name: de.pubText })).toHaveProperty('value', 'Hauptstr. 1')
  expect(item(1).queryByRole('textbox', { name: de.pubUrl })).toBeNull()
  expect(item(2).getByRole('textbox', { name: de.pubUrl })).toHaveProperty(
    'value',
    'https://example.org/karte',
  )
  expect(item(2).getByRole('combobox', { name: de.pubAccess })).toHaveProperty(
    'value',
    'authorized',
  )
})

test('edits every field, trims input, nulls non-link addresses, saves and refreshes discovery', async () => {
  const invalidate = await open()
  fireEvent.click(screen.getByRole('radio', { name: de.pubVisibilities.occupancy }))
  change(hours(), ' 48 ')
  change(item(1).getByRole('textbox', { name: de.pubText }), '  Kontakt West  ')
  change(item(1).getByRole('combobox', { name: de.pubKind }), 'contact')
  change(item(1).getByRole('combobox', { name: de.pubAccess }), 'owner')
  change(item(2).getByRole('textbox', { name: de.pubUrl }), ' https://example.org/neu ')
  fireEvent.click(screen.getByText(de.pubAdd))
  // a hidden address survives a detour through another kind, but is sent as null
  change(item(3).getByRole('combobox', { name: de.pubKind }), 'link')
  change(item(3).getByRole('textbox', { name: de.pubUrl }), 'https://example.org/x')
  change(item(3).getByRole('textbox', { name: de.pubText }), 'Weg')
  change(item(3).getByRole('combobox', { name: de.pubKind }), 'instructions')
  transport
    .mockResolvedValueOnce(done())
    .mockResolvedValueOnce(Response.json({ ...data, version: 4 }))
  save()
  await screen.findByText(de.saved)
  const request = transport.mock.calls[1][0] as Request
  expect(request.method).toBe('PUT')
  expect(request.url).toContain('/api/v1/resources/r1/publication')
  expect(await sent(1)).toEqual({
    version: 3,
    visibility: 'occupancy',
    owner_hours: 48,
    items: [
      { kind: 'contact', access: 'owner', text: 'Kontakt West', url: null },
      { kind: 'link', access: 'authorized', text: 'Karte', url: 'https://example.org/neu' },
      { kind: 'instructions', access: 'owner', text: 'Weg', url: null },
    ],
  })
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['discovery'] })
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['session', 'publication', 'r1'] })
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(3))
  // editing afterwards withdraws the stale success notice
  change(hours(), '25')
  await waitFor(() => expect(screen.queryByText(de.saved)).toBeNull())
})

test('adds restricted entries with focus, removes with confirmation and keeps focus', async () => {
  await open(empty)
  fireEvent.click(screen.getByText(de.pubAdd))
  expect(item(1).getByRole('combobox', { name: de.pubKind })).toHaveProperty('value', 'description')
  expect(item(1).getByRole('combobox', { name: de.pubAccess })).toHaveProperty('value', 'owner')
  expect(document.activeElement).toBe(item(1).getByRole('textbox', { name: de.pubText }))
  expect(screen.queryByText(de.pubNoItems)).toBeNull()
  const ask = confirm(false)
  const remove = screen.getByRole('button', { name: `${de.pubRemove}: ${de.pubItem} 1` })
  fireEvent.click(remove)
  expect(ask).toHaveBeenCalledWith(`${de.pubItem} 1: ${de.pubRemoveConfirm}`)
  item(1)
  ask.mockReturnValue(true)
  fireEvent.click(remove)
  screen.getByText(de.pubNoItems)
  expect(document.activeElement).toBe(screen.getByRole('heading', { name: de.pubItems }))
})

test('limits a publication to fifty entries', async () => {
  const items = Array.from({ length: 49 }, (_, index) => ({
    kind: 'description',
    access: 'public',
    text: `Eintrag ${index}`,
    url: null,
  }))
  await open({ ...data, items })
  const add = screen.getByText(de.pubAdd) as HTMLButtonElement
  expect(add.disabled).toBe(false)
  fireEvent.click(add)
  expect(add.disabled).toBe(true)
})

test('blocks invalid input with focus on the first problem and describes each one', async () => {
  await open({ ...data, items: [] })
  change(hours(), 'abc')
  fireEvent.click(screen.getByText(de.pubAdd))
  fireEvent.click(screen.getByText(de.pubAdd))
  const first = item(1).getByRole('textbox', { name: de.pubText })
  expect(first.getAttribute('aria-invalid')).toBe('false')
  save()
  expect(transport).toHaveBeenCalledTimes(1)
  expect(document.activeElement).toBe(hours())
  expect(hours().getAttribute('aria-invalid')).toBe('true')
  screen.getByRole('alert')
  screen.getByText(de.pubProblems.hours)
  expect(hours().getAttribute('aria-describedby')).toContain(
    (screen.getByText(de.pubProblems.hours) as HTMLElement).id,
  )
  change(hours(), '8761')
  screen.getByText(de.pubProblems.hours)
  change(hours(), '8760')
  expect(screen.queryByText(de.pubProblems.hours)).toBeNull()
  // empty and oversized text are both rejected
  save()
  expect(document.activeElement).toBe(first)
  expect(first.getAttribute('aria-invalid')).toBe('true')
  change(first, '   ')
  expect(first.getAttribute('aria-invalid')).toBe('true')
  change(first, 'x'.repeat(2001))
  expect(first.getAttribute('aria-invalid')).toBe('true')
  change(first, 'x'.repeat(2000))
  expect(first.getAttribute('aria-invalid')).toBe('false')
  change(item(2).getByRole('textbox', { name: de.pubText }), 'Zwei')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(transport).toHaveBeenCalledTimes(1)
})

test.each([
  ['a missing address', ''],
  ['plain http', 'http://example.org'],
  ['a relative path', '/karte'],
  ['text that is not an address', 'karte'],
  ['credentials with a user', 'https://anna@example.org'],
  ['credentials with only a password', 'https://:geheim@example.org'],
  ['an address above 2048 characters', `https://example.org/${'a'.repeat(2030)}`],
])('rejects a link with %s and accepts a clean https address', async (_name, address) => {
  await open({ ...data, items: [{ kind: 'link', access: 'public', text: 'Karte', url: address }] })
  save()
  expect(transport).toHaveBeenCalledTimes(1)
  expect(item(1).getByRole('textbox', { name: de.pubUrl }).getAttribute('aria-invalid')).toBe(
    'true',
  )
  screen.getByText(de.pubProblems.url)
  expect(document.activeElement).toBe(item(1).getByRole('textbox', { name: de.pubUrl }))
  change(item(1).getByRole('textbox', { name: de.pubUrl }), 'https://example.org/ok')
  expect(screen.queryByText(de.pubProblems.url)).toBeNull()
})

test('does not validate or send an address for non-link entries', async () => {
  await open({
    ...data,
    items: [{ kind: 'contact', access: 'public', text: 'Anna', url: 'http://alt' }],
  })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(data))
  save()
  await screen.findByText(de.saved)
  expect((await sent(1)).items).toEqual([
    { kind: 'contact', access: 'public', text: 'Anna', url: null },
  ])
})

test('maps conflicts, invalid input and failures to German messages and keeps the draft', async () => {
  await open()
  change(hours(), '30')
  transport.mockResolvedValueOnce(Response.json({ detail: 'secret' }, { status: 422 }))
  transport.mockResolvedValueOnce(Response.json(data))
  save()
  await screen.findByText(de.pubWriteErrors.invalid)
  expect(screen.queryByText('secret')).toBeNull()
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(3))
  expect(hours().value).toBe('30')
  transport.mockResolvedValueOnce(Response.json({}, { status: 500 }))
  transport.mockResolvedValueOnce(Response.json(data))
  save()
  await screen.findByText(de.pubWriteErrors.failed)
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  transport.mockRejectedValueOnce(new TypeError('offline'))
  transport.mockResolvedValueOnce(Response.json(data))
  save()
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(7))
  screen.getByText(de.pubWriteErrors.failed)
  expect(hours().value).toBe('30')
  expect(screen.queryByText(de.saved)).toBeNull()
})

test('reloads the editor after a conflict and does not refresh discovery', async () => {
  const invalidate = await open()
  change(hours(), '30')
  transport.mockResolvedValueOnce(Response.json({}, { status: 409 }))
  transport.mockResolvedValueOnce(Response.json({ ...data, version: 9, owner_hours: 12 }))
  save()
  await screen.findByText(de.pubWriteErrors.conflict)
  await waitFor(() => expect(hours().value).toBe('12'))
  expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['discovery'] })
})

test('drops the editor when a refresh fails after saving', async () => {
  await open()
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json({}, { status: 403 }))
  save()
  await screen.findByText(de.pubLoadError)
  expect(screen.queryByText(de.pubExplain)).toBeNull()
})
