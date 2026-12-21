import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Bookings } from '../src/Bookings'
import { de } from '../src/de'
import { cleanDrafts, useDraft } from '../src/draft'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const field = (id: string, kind: string, choices: string[] = []) => ({
  id,
  label: `Extra ${id}`,
  kind,
  choices,
  required: false,
  personal: false,
  visibility: 'restricted',
  minimum: null,
  maximum: null,
  version: 2,
  inherited: false,
  approved: false,
})
const page = {
  draft_scope: 'actor',
  default_values: {},
  timezone: 'Europe/Berlin',
  fields: [
    field('text', 'text'),
    field('multi', 'multiline'),
    field('num', 'number'),
    field('flag', 'checkbox'),
    field('pick', 'dropdown', ['A', 'B']),
  ],
  groups: {
    enabled: true,
    default_id: 'g1',
    groups: [
      { id: 'g1', name: 'Turnen' },
      { id: 'g2', name: 'Tennis' },
    ],
  },
  bookings: [] as object[],
}
const plain = { ...page, fields: [], groups: { enabled: false, default_id: null, groups: [] } }
// 2027-03-27 00:00 to 2027-03-29 00:00 in Europe/Berlin, across the spring transition.
const booking = {
  id: 'b1',
  start_utc: 1806102000,
  end_utc: 1806271200,
  timezone: 'Europe/Berlin',
  kind: 'all_day',
  purpose: 'Ausflug',
  group: 'Turnen',
  answers: [
    { label: 'Fahrer', value: 'Kim' },
    { label: 'Anhänger', value: true },
    { label: 'Kindersitz', value: false },
  ],
}
const json = (body: unknown, status = 200) => Response.json(body as object, { status })
const posts: Record<string, unknown>[] = []

function serve(current: object, ...results: (Response | Error)[]) {
  transport.mockImplementation(async (input) => {
    const request = input as Request
    if (request.method === 'GET') return json(current)
    posts.push(await request.json())
    const result = results.shift() as Response | Error
    if (result instanceof Error) throw result
    return result
  })
}
async function open() {
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      <Bookings id="bus" zone="Europe/Berlin" />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: de.book }))
  return client
}
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
const check = (label: string) => fireEvent.click(screen.getByLabelText(label))
const submit = () => fireEvent.click(screen.getByRole('button', { name: de.bookSubmit }))
const ready = () => screen.findByRole('button', { name: de.bookSubmit })

const stored = new Map<string, string>()
beforeEach(() => {
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
    removeItem: (key: string) => stored.delete(key),
    key: (index: number) => [...stored.keys()][index],
    get length() {
      return stored.size
    },
  })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  stored.clear()
  transport.mockReset()
  posts.length = 0
})

test('recovers only the same account after expiry and requires a reviewed submission', async () => {
  serve({ ...page, default_values: { text: 'Robin' } })
  const client = await open()
  await ready()
  expect(screen.getByLabelText('Extra text')).toHaveProperty('value', 'Robin')
  type(de.bookPurpose, 'Private')
  transport.mockImplementation(async () => json({}, 401))
  await client.invalidateQueries()
  await screen.findByRole('alert')
  serve({ ...page, draft_scope: 'another' })
  await client.invalidateQueries()
  await ready()
  expect(screen.getByLabelText(de.bookPurpose)).toHaveProperty('value', '')
  serve(page, json(booking, 201))
  await client.invalidateQueries()
  await screen.findByText(de.restored)
  expect(screen.getByLabelText(de.bookPurpose)).toHaveProperty('value', 'Private')
  const button = await ready()
  fireEvent.submit(button.closest('form') as HTMLFormElement)
  expect(posts).toEqual([])
  fireEvent.click(screen.getByText(de.review))
  submit()
  await screen.findByText(new RegExp(de.bookConfirmed))
  expect(stored.size).toBe(0)
})

test('separates unsaved changes when switching resources', () => {
  const { result, rerender } = renderHook(
    (resource: string) => useDraft('actor', resource, 'create', '1', ''),
    { initialProps: 'room' },
  )
  act(() => result.current.setValue('Team'))
  rerender('bus')
  expect(result.current.value).toBe('')
  rerender('room')
  expect(result.current.value).toBe('Team')
})

test('drops expired and broken records, retaining other local settings', () => {
  stored.set('booking-draft:broken', '{')
  stored.set('booking-draft:old', JSON.stringify({ expires: Date.now() }))
  stored.set('view', 'week')
  cleanDrafts()
  expect([...stored]).toEqual([['view', 'week']])
})

test('rejects stale definitions and clears drafts across tabs and at the original deadline', async () => {
  serve(page)
  const client = await open()
  await ready()
  type(de.bookPurpose, 'Team')
  serve(plain)
  await client.invalidateQueries()
  await screen.findByText(de.staleDraft)
  fireEvent.submit(screen.getByText(de.discard).closest('form') as HTMLFormElement)
  fireEvent.click(screen.getByText(de.discard))
  expect(stored.size).toBe(0)
  type(de.bookPurpose, 'Camp')
  const [key] = stored.keys()
  stored.clear()
  fireEvent(window, new StorageEvent('storage', { key: 'other' }))
  expect(screen.getByLabelText(de.bookPurpose)).toHaveProperty('value', 'Camp')
  fireEvent(window, new StorageEvent('storage', { key }))
  expect(screen.getByLabelText(de.bookPurpose)).toHaveProperty('value', '')
  vi.useFakeTimers()
  type(de.bookPurpose, 'Test')
  vi.advanceTimersByTime(3600000)
  type(de.bookPurpose, 'Trip')
  act(() => vi.advanceTimersByTime(23 * 3600000))
  expect(stored.size).toBe(0)
  fireEvent(window, new StorageEvent('storage'))
  expect(screen.getByLabelText(de.bookPurpose)).toHaveProperty('value', '')
})

test('books with all inputs, confirms, resets and uses a new request id afterwards', async () => {
  serve(page, json(booking, 201), json(booking, 201))
  await open()
  await ready()
  screen.getByText(de.bookNone)
  type(de.bookStartDate, '27.03.')
  type(de.bookStartTime, '10:00')
  type(de.bookEndDate, '28.03.')
  type(de.bookEndTime, '11:00')
  type(de.bookGroup, 'g2')
  type(de.bookPurpose, 'Ausflug')
  type('Extra text', 'Kim')
  type('Extra multi', ' ')
  type('Extra num', '3')
  check('Extra flag')
  type('Extra pick', 'B')
  submit()
  expect((await screen.findByRole('status')).textContent).toBe(
    `${de.bookConfirmed}: 27.03.2027 – 28.03.2027 · ${de.bookAllDay}`,
  )
  expect(posts[0]).toEqual({
    request_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
    timezone: 'Europe/Berlin',
    interval: {
      start_date: '27.03.',
      start_time: '10:00',
      end_date: '28.03.',
      end_time: '11:00',
      all_day: false,
      open_end: false,
    },
    purpose: 'Ausflug',
    group_id: 'g2',
    values: { text: 'Kim', num: 3, flag: true, pick: 'B' },
    versions: { text: 2, multi: 2, num: 2, flag: 2, pick: 2 },
  })
  expect(screen.getByLabelText<HTMLInputElement>(de.bookPurpose).value).toBe('')
  expect(screen.getByLabelText<HTMLSelectElement>(de.bookGroup).value).toBe('g1')
  submit()
  await waitFor(() => expect(posts).toHaveLength(2))
  expect(posts[1].request_id).not.toBe(posts[0].request_id)
})

test('omits hidden times for open-end and all-day bookings', async () => {
  serve(plain, json({}, 500), json({}, 500))
  await open()
  await ready()
  expect(screen.queryByLabelText(de.bookGroup)).toBeNull()
  type(de.bookStartTime, '10:00')
  type(de.bookEndTime, '11:00')
  check(de.bookOpenEnd)
  expect(screen.queryByLabelText(de.bookEndTime)).toBeNull()
  submit()
  await screen.findByRole('alert')
  check(de.bookAllDay)
  expect(screen.queryByLabelText(de.bookStartTime)).toBeNull()
  expect(screen.queryByLabelText(de.bookOpenEnd)).toBeNull()
  submit()
  await waitFor(() => expect(posts).toHaveLength(2))
  expect(posts.map((post) => [post.interval, post.group_id])).toMatchObject([
    [{ start_time: '10:00', end_time: '', open_end: true }, null],
    [{ start_time: '', end_time: '', open_end: false, all_day: true }, null],
  ])
})

test('keeps input and request id across retries until the request is a duplicate', async () => {
  const conflict = { start_utc: 1806138000, end_utc: 1806141600, kind: 'timed' }
  serve(
    plain,
    new TypeError('offline'),
    json({ detail: { ...conflict, group: 'Tennis' } }, 409),
    json({ detail: { ...conflict, group: null } }, 409),
    json({ detail: 'changed' }, 409),
    json({ detail: 'duplicate' }, 409),
    json({ detail: 'other' }, 409),
  )
  await open()
  await ready()
  type(de.bookPurpose, 'Training')
  const expected = [
    de.bookFailed,
    `${de.bookConflict}: 27.03.2027, 10:00 – 27.03.2027, 11:00 · Tennis`,
    `${de.bookConflict}: 27.03.2027, 10:00 – 27.03.2027, 11:00`,
    de.bookChanged,
    de.bookDuplicate,
    de.bookFailed,
  ]
  for (const [index, message] of expected.entries()) {
    submit()
    await waitFor(() => expect(posts).toHaveLength(index + 1))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(message))
    await ready()
  }
  expect(screen.getByLabelText<HTMLTextAreaElement>(de.bookPurpose).value).toBe('Training')
  const ids = posts.map((post) => post.request_id)
  expect(new Set(ids.slice(0, 5)).size).toBe(1)
  expect(ids[5]).not.toBe(ids[0])
})

test('shows field errors inline and clears them on edit', async () => {
  serve(
    page,
    json({ detail: { start_date: 'date', group_id: 'required', num: 'invalid' } }, 422),
    json({ detail: [{ msg: 'x' }] }, 422),
  )
  await open()
  await ready()
  submit()
  await screen.findByText(de.bookErrors.date)
  screen.getByText(de.bookErrors.required)
  screen.getByText(de.bookErrors.invalid)
  expect(screen.getByRole('alert').textContent).toBe(de.bookInvalid)
  const start = screen.getByLabelText(de.bookStartDate)
  expect(start.getAttribute('aria-invalid')).toBe('true')
  expect(
    document.getElementById(start.getAttribute('aria-describedby') as string)?.textContent,
  ).toBe(de.bookErrors.date)
  type(de.bookStartDate, '1.4.')
  expect(screen.queryByText(de.bookErrors.date)).toBeNull()
  submit()
  await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(de.bookFailed))
})

test('lists own bookings with inclusive days and drops them when access is lost', async () => {
  serve({
    ...plain,
    bookings: [
      booking,
      { ...booking, id: 'b2', end_utc: 1806188400, group: null, answers: [] },
      { ...booking, id: 'b3', kind: 'open', start_utc: 1806138000, answers: [] },
      { ...booking, id: 'b4', kind: 'timed', start_utc: 0, end_utc: 3600, timezone: 'UTC' },
    ],
  })
  const client = await open()
  await screen.findByText(`27.03.2027 – 28.03.2027 · ${de.bookAllDay}`)
  screen.getByText(`27.03.2027 · ${de.bookAllDay}`)
  screen.getByText(`27.03.2027, 10:00 – 28.03.2027 · ${de.bookOpenEnd}`)
  screen.getByText('01.01.1970, 00:00 – 01.01.1970, 01:00 (UTC)')
  expect(screen.getAllByText(`Anhänger: ${de.bookYes}`)).toHaveLength(2)
  expect(screen.getAllByText(`Kindersitz: ${de.bookNo}`)).toHaveLength(2)
  expect(screen.getAllByText('Fahrer: Kim')).toHaveLength(2)
  transport.mockImplementation(async () => json({}, 403))
  await client.invalidateQueries()
  await screen.findByText(de.bookLoadError, { exact: false })
  expect(screen.queryByText('Ausflug')).toBeNull()
  expect(screen.queryByRole('button', { name: de.bookSubmit })).toBeNull()
  serve(plain)
  fireEvent.click(screen.getByRole('button', { name: de.check }))
  await screen.findByText(de.bookNone)
  fireEvent.click(screen.getByRole('button', { name: de.book }))
  expect(screen.queryByText(de.bookNone)).toBeNull()
})

test('sends no group until one is chosen when there is no default', async () => {
  serve({ ...page, fields: [], groups: { ...page.groups, default_id: null } }, json({}, 500))
  await open()
  await ready()
  expect(screen.getByLabelText<HTMLSelectElement>(de.bookGroup).value).toBe('')
  submit()
  await screen.findByRole('alert')
  expect(posts[0].group_id).toBeNull()
})
