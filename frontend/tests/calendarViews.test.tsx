import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { CalendarViews } from '../src/CalendarViews'
import { de } from '../src/de'
import type { components } from '../src/schema'

type Resource = components['schemas']['CalendarResource']
type Entry = components['schemas']['CalendarEntry']

const bus: Resource = { slug: 'bus', name: 'Bus', timezone: 'Europe/Berlin', resource_id: 'b' }
const room: Resource = {
  slug: 'room',
  name: 'Raum',
  timezone: 'America/New_York',
  resource_id: 'r',
}
const hall: Resource = { slug: 'hall', name: 'Halle', timezone: 'Europe/Berlin', resource_id: null }

const entry = (slug: string, start: string, end: string, extra: Partial<Entry> = {}): Entry => ({
  slug,
  start_utc: Date.parse(start) / 1000,
  end_utc: Date.parse(end) / 1000,
  kind: 'timed',
  group: null,
  mine: false,
  purpose: null,
  answers: [],
  ...extra,
})

const small = vi.fn()
const store = new Map<string, string>()

beforeEach(() => {
  // Node's own localStorage global hides the one of jsdom and is unusable without a file.
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
  })
  vi.useFakeTimers({ toFake: ['Date'] })
  // Monday 2027-03-01, 09:00 in Berlin.
  vi.setSystemTime(new Date('2027-03-01T08:00:00Z'))
  small.mockReturnValue({ matches: false })
  vi.stubGlobal('matchMedia', small)
})

afterEach(() => {
  cleanup()
  store.clear()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function show(resources: Resource[], entries: Entry[] = [], occupancy: Entry[] = entries) {
  const select = vi.fn()
  const view = render(
    <CalendarViews
      resources={resources}
      entries={entries}
      occupancy={occupancy}
      onSelect={select}
    />,
  )
  return { ...view, select }
}

const button = (name: string) => screen.getByRole('button', { name })
const press = (name: string) => fireEvent.click(button(name))
const view = (name: keyof typeof de.cvViews) => press(de.cvViews[name])
const pressed = (name: keyof typeof de.cvViews) =>
  button(de.cvViews[name]).getAttribute('aria-pressed')
const goTo = (value: string) =>
  fireEvent.change(screen.getByLabelText(de.cvDate), { target: { value } })
const headings = () => screen.getAllByRole('heading', { level: 2 }).map((item) => item.textContent)
const slots = (resource: Resource) =>
  within(
    screen.getByRole('group', {
      name: `${de.cvFree}: ${resource.name} (${resource.timezone})`,
    }),
  )
const free = (resource: Resource) =>
  slots(resource)
    .queryAllByRole('button')
    .map((item) => item.textContent?.slice(0, 5))
const hours = (from: number, to: number) =>
  Array.from({ length: to - from }, (_, index) => `${String(from + index).padStart(2, '0')}:00`)
const range = () => within(screen.getByRole('form', { name: de.cvRange }))
const fill = (label: string, value: string) =>
  fireEvent.change(range().getByLabelText(label), { target: { value } })
const proceed = () => fireEvent.click(range().getByRole('button', { name: de.cvContinue }))

test('test__calendar_views__without_resources', () => {
  show([])
  expect(screen.getByText(de.cvNoResources)).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

test.each([
  // a wide screen starts with the month
  [false, null, 'month'],
  // a small screen starts with the agenda
  [true, null, 'agenda'],
  // the last selection wins over the screen size
  [true, 'week', 'week'],
  // an unknown stored value is ignored
  [true, 'year', 'agenda'],
] as const)('test__calendar_views__default_view %s %s', (matches, last, expected) => {
  small.mockReturnValue({ matches })
  if (last) localStorage.setItem('cv-view', last)
  show([bus])
  expect(pressed(expected)).toBe('true')
})

test('test__calendar_views__remembers_the_selected_view', () => {
  show([bus])
  view('week')
  cleanup()
  show([bus])
  expect(pressed('week')).toBe('true')
})

test('test__agenda__lists_current_entries_by_local_month_with_allowed_details', () => {
  show(
    [bus, room],
    [
      // 00:30 on April 1 in Berlin, but earlier than the March entry in New York below
      entry('bus', '2027-03-31T22:30:00Z', '2027-03-31T23:30:00Z'),
      entry('room', '2027-04-01T02:00:00Z', '2027-04-01T03:00:00Z'),
      entry('bus', '2027-02-27T23:00:00Z', '2027-03-01T23:00:00Z', {
        kind: 'all_day',
        mine: true,
        group: 'Turnen',
        purpose: 'Wettkampf',
        answers: [
          { label: 'Anhänger', value: true },
          { label: 'Fahrer', value: false },
          { label: 'Plätze', value: 9 },
        ],
      }),
      entry('bus', '2027-04-02T10:00:00Z', '2027-04-02T11:00:00Z'),
      // already over
      entry('bus', '2027-03-01T06:00:00Z', '2027-03-01T08:00:00Z', { purpose: 'vorbei' }),
      // its resource is not shown
      entry('gone', '2027-03-05T10:00:00Z', '2027-03-05T11:00:00Z', { purpose: 'fremd' }),
    ],
  )
  view('agenda')
  expect(headings()).toEqual(['Februar 2027', 'März 2027', 'April 2027', de.cvRange])
  expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
    `Bus (Europe/Berlin)28.02.2027 – 01.03.2027 · ${de.bookAllDay}★ ${de.cvMine}TurnenWettkampfAnhänger: ${de.bookYes}Fahrer: ${de.bookNo}Plätze: 9`,
    'Raum (America/New_York)31.03.2027, 22:00 – 31.03.2027, 23:00',
    'Bus (Europe/Berlin)01.04.2027, 00:30 – 01.04.2027, 01:30',
    'Bus (Europe/Berlin)02.04.2027, 12:00 – 02.04.2027, 13:00',
  ])
  expect(screen.queryByLabelText(de.cvDate)).toBeNull()
})

test('test__agenda__empty', () => {
  show([hall])
  view('agenda')
  expect(screen.getByText(de.noOccupancy)).toBeTruthy()
  expect(screen.queryByRole('form')).toBeNull()
})

test('test__month__places_entries_on_resource_local_dates', () => {
  show(
    [bus, room],
    [
      // ends at local midnight, so March 4 stays unmarked
      entry('bus', '2027-03-02T09:00:00Z', '2027-03-03T23:00:00Z', { mine: true }),
      // 21:00 on March 9 in New York, already March 10 in Berlin
      entry('room', '2027-03-10T02:00:00Z', '2027-03-10T03:00:00Z'),
      entry('bus', '2027-03-09T10:00:00Z', '2027-03-09T11:00:00Z'),
    ],
  )
  const table = screen.getByRole('table', { name: 'März 2027' })
  expect(
    within(table)
      .getAllByRole('columnheader')
      .map((item) => item.textContent),
  ).toEqual(['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'])
  const marked = within(table)
    .getAllByRole('button')
    .map((item) => item.getAttribute('aria-label'))
  expect(marked).toHaveLength(31)
  expect(marked.filter((name) => name?.includes(de.cvCount))).toEqual([
    `02.03.2027, ${de.cvCount}: 1 (Bus), ${de.cvMine}`,
    `03.03.2027, ${de.cvCount}: 1 (Bus), ${de.cvMine}`,
    `09.03.2027, ${de.cvCount}: 2 (Raum, Bus)`,
  ])
  press(`09.03.2027, ${de.cvCount}: 2 (Raum, Bus)`)
  expect(pressed('day')).toBe('true')
  expect(headings()[0]).toBe('Di, 09.03.2027')
  expect(screen.getAllByRole('listitem')).toHaveLength(2)
})

test('test__week__starts_on_monday_and_opens_a_day', () => {
  show([bus], [entry('bus', '2027-03-07T10:00:00Z', '2027-03-07T11:00:00Z')])
  view('week')
  goTo('2027-03-07')
  expect(headings()[0]).toBe('01.03.2027 – 07.03.2027')
  expect(
    screen
      .getAllByRole('heading', { level: 3 })
      .map((item) => item.textContent)
      .slice(0, 2),
  ).toEqual(['Mo, 01.03.2027', 'Di, 02.03.2027'])
  expect(screen.getAllByText(de.cvNoEntries)).toHaveLength(6)
  expect(screen.getByText('07.03.2027, 11:00 – 07.03.2027, 12:00')).toBeTruthy()
  press('So, 07.03.2027')
  expect(headings()[0]).toBe('So, 07.03.2027')
})

test.each([
  ['month', 'April 2027', 'Februar 2027', 'März 2027'],
  ['week', '08.03.2027 – 14.03.2027', '22.02.2027 – 28.02.2027', '01.03.2027 – 07.03.2027'],
  ['day', 'Di, 02.03.2027', 'So, 28.02.2027', 'Mo, 01.03.2027'],
] as const)('test__calendar_views__navigation %s', (name, next, previous, today) => {
  show([bus])
  view(name)
  press(de.cvNext)
  expect(headings()[0]).toBe(next)
  press(de.cvToday)
  press(de.cvPrevious)
  expect(headings()[0]).toBe(previous)
  press(de.cvToday)
  expect(headings()[0]).toBe(today)
})

test('test__calendar_views__date_input', () => {
  show([bus])
  goTo('2028-01-31')
  expect(headings()[0]).toBe('Januar 2028')
  press(de.cvNext)
  expect(headings()[0]).toBe('Februar 2028')
  goTo('')
  expect(headings()[0]).toBe('März 2027')
})

test('test__day__offers_only_future_unblocked_slots_of_bookable_resources', () => {
  const hidden = entry('bus', '2027-03-01T11:30:00Z', '2027-03-01T13:00:00Z', {
    purpose: 'verborgen',
  })
  const other = entry('room', '2027-03-01T14:00:00Z', '2027-03-01T15:00:00Z')
  const { select } = show([bus, hall], [], [hidden, other])
  view('day')
  expect(screen.getByText(de.cvNoEntries)).toBeTruthy()
  expect(screen.queryByText('verborgen')).toBeNull()
  expect(free(bus)).toEqual(['10:00', '11:00', ...hours(14, 24)])
  expect(screen.queryByRole('group', { name: new RegExp(hall.name) })).toBeNull()

  fireEvent.click(slots(bus).getByRole('button', { name: '10:00 – 11:00' }))
  expect(select).toHaveBeenLastCalledWith(bus, {
    start_date: '01.03.2027',
    end_date: '01.03.2027',
    start_time: '10:00',
    end_time: '11:00',
    all_day: false,
    open_end: false,
  })
  fireEvent.click(slots(bus).getByRole('button', { name: '23:00 – 00:00' }))
  expect(select).toHaveBeenLastCalledWith(bus, {
    start_date: '01.03.2027',
    end_date: '02.03.2027',
    start_time: '23:00',
    end_time: '00:00',
    all_day: false,
    open_end: false,
  })
})

test('test__day__uses_the_resource_zone_for_slots', () => {
  show([room])
  view('day')
  goTo('2027-03-01')
  // 08:00 UTC is 03:00 in New York.
  expect(free(room)).toEqual(hours(4, 24))
})

test.each([
  // 02:00 does not exist, so no slot starts or ends there
  '2027-03-28',
  // 02:00 happens twice, which the server rejects as ambiguous
  '2027-10-31',
])('test__day__skips_slots_at_a_clock_change %s', (date) => {
  show([bus])
  view('day')
  goTo(date)
  expect(free(bus)).toEqual(['00:00', ...hours(3, 24)])
})

test('test__day__without_free_slots', () => {
  show([bus])
  view('day')
  goTo('2027-02-28')
  expect(slots(bus).getByText(de.cvNoFree)).toBeTruthy()
})

test('test__range__single_resource_needs_no_picker', () => {
  const { select } = show([bus, hall])
  expect(range().queryByRole('combobox')).toBeNull()
  expect((range().getByLabelText(de.bookStartDate) as HTMLInputElement).value).toBe('01.03.2027')
  fill(de.bookStartDate, ' 05.03.2027 ')
  fill(de.bookEndDate, '')
  fill(de.bookStartTime, '10:00')
  fireEvent.click(range().getByLabelText(de.bookAllDay))
  proceed()
  expect(select).toHaveBeenCalledWith(bus, {
    start_date: '05.03.2027',
    end_date: '05.03.2027',
    start_time: '',
    end_time: '',
    all_day: true,
    open_end: false,
  })
})

test('test__range__picks_among_bookable_resources_and_refills_dates', () => {
  const { select } = show([bus, room, hall])
  view('day')
  goTo('2027-03-08')
  expect(
    range()
      .getAllByRole('option')
      .map((item) => item.textContent),
  ).toEqual(['Bus (Europe/Berlin)', 'Raum (America/New_York)'])
  fireEvent.change(range().getByRole('combobox'), { target: { value: 'room' } })
  fill(de.bookEndDate, '09.03.2027')
  fill(de.bookStartTime, '10:00')
  fill(de.bookEndTime, '12:30')
  proceed()
  expect(select).toHaveBeenCalledWith(room, {
    start_date: '08.03.2027',
    end_date: '09.03.2027',
    start_time: '10:00',
    end_time: '12:30',
    all_day: false,
    open_end: false,
  })
})

test('test__range__drops_a_resource_that_is_no_longer_bookable', () => {
  const yard: Resource = { ...bus, slug: 'yard', name: 'Hof', resource_id: 'y' }
  const { select, rerender } = show([bus, room, yard])
  fireEvent.change(range().getByRole('combobox'), { target: { value: 'room' } })
  const lost = { ...room, resource_id: null }
  rerender(
    <CalendarViews resources={[bus, lost, yard]} entries={[]} occupancy={[]} onSelect={select} />,
  )
  proceed()
  expect(select).toHaveBeenLastCalledWith(bus, expect.anything())
  rerender(<CalendarViews resources={[lost]} entries={[]} occupancy={[]} onSelect={select} />)
  expect(screen.queryByRole('form')).toBeNull()
})
