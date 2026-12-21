import { type FormEvent, useState } from 'react'
import { Button } from './components/ui/button'
import { de } from './de'
import { period } from './period'
import type { components } from './schema'

type Schema = components['schemas']
type Resource = Schema['CalendarResource']
type Entry = Schema['CalendarEntry']
type Select = (resource: Resource, interval: Schema['LocalInterval']) => void
// An entry with its resource and the first and last local date it occupies there.
type Placed = Entry & { resource: Resource; first: string; last: string }

const views = ['month', 'week', 'day', 'agenda'] as const
type View = (typeof views)[number]

const stored = 'cv-view'
const hour = 3_600_000
const day = 24 * hour
const control = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'

// Civil dates are YYYY-MM-DD strings and all arithmetic on them is UTC, never the browser zone.
const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10)
const add = (date: string, days: number) => iso(Date.parse(date) + days * day)
const monday = (date: string) => add(date, -((new Date(date).getUTCDay() + 6) % 7))
const german = (date: string) => `${date.slice(8)}.${date.slice(5, 7)}.${date.slice(0, 4)}`
const addMonths = (date: string, months: number) =>
  iso(Date.UTC(Number(date.slice(0, 4)), Number(date.slice(5, 7)) - 1 + months, 1))

const monthName = new Intl.DateTimeFormat('de-DE', {
  timeZone: 'UTC',
  month: 'long',
  year: 'numeric',
})
const weekday = new Intl.DateTimeFormat('de-DE', { timeZone: 'UTC', weekday: 'short' })
const month = (date: string) => monthName.format(Date.parse(date))
const dated = (date: string) => `${weekday.format(Date.parse(date))}, ${german(date)}`

const zones = new Map<string, Intl.DateTimeFormat>()

// The wall clock of an instant in a zone, as "YYYY-MM-DD HH:MM:SS".
function wall(timeZone: string, ms: number) {
  let format = zones.get(timeZone)
  if (!format) {
    format = new Intl.DateTimeFormat('sv-SE', { timeZone, dateStyle: 'short', timeStyle: 'medium' })
    zones.set(timeZone, format)
  }
  return format.format(ms)
}

// The instant of a full local hour, or null if a clock change skips or repeats it.
function instant(timeZone: string, date: string, hours: number) {
  const local = Date.parse(date) + hours * hour
  const read = (ms: number) => Date.parse(`${wall(timeZone, ms).replace(' ', 'T')}Z`)
  const found = new Set(
    [local - day, local + day]
      .map((near) => local - (read(near) - near))
      .filter((candidate) => read(candidate) === local),
  )
  const [first] = found
  return found.size === 1 ? first : null
}

const on = (entries: Placed[], date: string) =>
  entries.filter((entry) => entry.first <= date && date <= entry.last)

function Entries({ entries }: { entries: Placed[] }) {
  return (
    <ul className="grid min-w-0 gap-3">
      {entries.map((entry) => (
        <li
          key={`${entry.slug} ${entry.start_utc}`}
          className={`min-w-0 border-l-4 pl-3 wrap-anywhere ${entry.mine ? 'border-primary' : 'border-border'}`}
        >
          <p className="font-semibold">
            {entry.resource.name} ({entry.resource.timezone})
          </p>
          <p>{period({ ...entry, timezone: entry.resource.timezone })}</p>
          {entry.mine && <p className="font-semibold">★ {de.cvMine}</p>}
          {entry.group && <p>{entry.group}</p>}
          {entry.purpose && <p className="whitespace-pre-wrap">{entry.purpose}</p>}
          {entry.answers.map((answer, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: Read-only rows; labels can repeat.
            <p key={index}>
              {answer.label}:{' '}
              {typeof answer.value === 'boolean'
                ? answer.value
                  ? de.bookYes
                  : de.bookNo
                : answer.value}
            </p>
          ))}
        </li>
      ))}
    </ul>
  )
}

function Month({
  date,
  entries,
  open,
}: {
  date: string
  entries: Placed[]
  open: (date: string) => void
}) {
  const first = `${date.slice(0, 8)}01`
  const start = monday(first)
  const next = addMonths(first, 1)
  const weeks: string[][] = []
  for (let week = start; week < next; week = add(week, 7))
    weeks.push([0, 1, 2, 3, 4, 5, 6].map((offset) => add(week, offset)))
  return (
    <table className="w-full table-fixed border-collapse" aria-label={month(date)}>
      <thead>
        <tr>
          {weeks[0].map((cell) => (
            <th key={cell} scope="col" className="p-1 text-sm">
              {weekday.format(Date.parse(cell))}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {weeks.map((week) => (
          <tr key={week[0]}>
            {week.map((cell) => {
              if (cell < first || cell >= next) return <td key={cell} />
              const found = on(entries, cell)
              const names = [...new Set(found.map((entry) => entry.resource.name))].join(', ')
              const mine = found.some((entry) => entry.mine)
              return (
                <td key={cell} className="border border-border p-0 align-top">
                  <button
                    type="button"
                    className="flex min-h-16 w-full min-w-0 cursor-pointer flex-col items-center overflow-hidden p-1 text-sm hover:bg-accent"
                    aria-label={`${german(cell)}${found.length ? `, ${de.cvCount}: ${found.length} (${names})` : ''}${mine ? `, ${de.cvMine}` : ''}`}
                    onClick={() => open(cell)}
                  >
                    <span className="font-semibold">{Number(cell.slice(8))}</span>
                    {found.length > 0 && (
                      <span className="rounded-full bg-accent px-1 sm:hidden">
                        {mine && '★'}
                        {found.length}
                      </span>
                    )}
                    {found.map((entry) => (
                      <span
                        key={`${entry.slug} ${entry.start_utc}`}
                        className="hidden w-full truncate rounded bg-accent px-1 text-xs sm:block"
                      >
                        {entry.mine && '★ '}
                        {entry.resource.name}
                      </span>
                    ))}
                  </button>
                </td>
              )
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Week({
  date,
  entries,
  open,
}: {
  date: string
  entries: Placed[]
  open: (date: string) => void
}) {
  const start = monday(date)
  return (
    <ol className="grid min-w-0 gap-4">
      {[0, 1, 2, 3, 4, 5, 6].map((offset) => {
        const cell = add(start, offset)
        const found = on(entries, cell)
        return (
          <li key={cell} className="grid min-w-0 gap-2 border-t border-border pt-3">
            <h3>
              <Button variant="outline" onClick={() => open(cell)}>
                {dated(cell)}
              </Button>
            </h3>
            {found.length ? <Entries entries={found} /> : <p>{de.cvNoEntries}</p>}
          </li>
        )
      })}
    </ol>
  )
}

function Slots({
  resource,
  date,
  busy,
  onSelect,
}: {
  resource: Resource
  date: string
  busy: Entry[]
  onSelect: Select
}) {
  const taken = busy.filter((entry) => entry.slug === resource.slug)
  const hours = Array.from({ length: 25 }, (_, index) => instant(resource.timezone, date, index))
  const now = Date.now()
  const free = hours.slice(0, 24).flatMap((start, index) => {
    const end = hours[index + 1]
    const open =
      start !== null &&
      end !== null &&
      start > now &&
      !taken.some((entry) => start < entry.end_utc * 1000 && end > entry.start_utc * 1000)
    return open ? [index] : []
  })
  const clock = (value: number) => `${String(value % 24).padStart(2, '0')}:00`
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 font-semibold wrap-anywhere">
        {de.cvFree}: {resource.name} ({resource.timezone})
      </legend>
      {free.length === 0 ? (
        <p>{de.cvNoFree}</p>
      ) : (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {free.map((index) => (
            <button
              key={index}
              type="button"
              className="min-h-12 min-w-0 cursor-pointer rounded-lg border border-primary bg-card p-1 text-sm font-semibold text-primary hover:bg-accent"
              onClick={() =>
                onSelect(resource, {
                  start_date: german(date),
                  end_date: german(index === 23 ? add(date, 1) : date),
                  start_time: clock(index),
                  end_time: clock(index + 1),
                  all_day: false,
                  open_end: false,
                })
              }
            >
              {clock(index)} – {clock(index + 1)}
            </button>
          ))}
        </div>
      )}
    </fieldset>
  )
}

function Agenda({ entries }: { entries: Placed[] }) {
  const now = Date.now()
  const upcoming = entries
    .filter((entry) => entry.end_utc * 1000 > now)
    .sort((a, b) => a.start_utc - b.start_utc)
  if (upcoming.length === 0) return <p>{de.noOccupancy}</p>
  const months = new Map<string, Placed[]>()
  for (const entry of upcoming) {
    const key = entry.first.slice(0, 7)
    const found = months.get(key)
    if (found) found.push(entry)
    else months.set(key, [entry])
  }
  // Zones differ, so a later instant can still belong to an earlier local month.
  return [...months].sort().map(([key, found]) => (
    <section key={key} className="grid min-w-0 gap-3">
      <h2>{month(`${key}-01`)}</h2>
      <Entries entries={found} />
    </section>
  ))
}

function Range({
  bookable,
  date,
  onSelect,
}: {
  bookable: Resource[]
  date: string
  onSelect: Select
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const text = (name: string) => String(data.get(name)).trim()
    const all_day = data.has('all_day')
    onSelect(bookable.find((item) => item.slug === data.get('resource')) ?? bookable[0], {
      start_date: text('start_date'),
      end_date: text('end_date') || text('start_date'),
      start_time: all_day ? '' : text('start_time'),
      end_time: all_day ? '' : text('end_time'),
      all_day,
      open_end: false,
    })
  }
  function part(name: string, label: string, hint: string, initial: string, className = '') {
    return (
      <label className={className}>
        {label}
        <input
          name={name}
          className={control}
          autoComplete="off"
          placeholder={hint}
          defaultValue={initial}
        />
      </label>
    )
  }
  const time = 'group-has-[input:checked]:hidden'
  return (
    <form
      aria-label={de.cvRange}
      className="group grid min-w-0 gap-3 border-t border-border pt-5"
      onSubmit={submit}
    >
      <h2>{de.cvRange}</h2>
      {bookable.length > 1 && (
        <label>
          {de.cvResource}
          <select name="resource" className={control}>
            {bookable.map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.name} ({item.timezone})
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="flex min-h-12 items-center gap-3 font-semibold">
        <input type="checkbox" name="all_day" className="size-6 shrink-0" />
        {de.bookAllDay}
      </label>
      {/* The key refills the dates when another day is shown. */}
      <div key={date} className="grid gap-3 sm:grid-cols-2">
        {part('start_date', de.bookStartDate, de.bookDateHint, german(date))}
        {part('start_time', de.bookStartTime, de.bookTimeHint, '', time)}
        {part('end_date', de.bookEndDate, de.bookDateHint, german(date))}
        {part('end_time', de.bookEndTime, de.bookTimeHint, '', time)}
      </div>
      <Button type="submit">{de.cvContinue}</Button>
    </form>
  )
}

export function CalendarViews({
  resources,
  entries,
  occupancy,
  onSelect,
}: {
  resources: Resource[]
  // What to show; may be narrowed by filters.
  entries: Entry[]
  // Everything that blocks time, never narrowed by filters.
  occupancy: Entry[]
  onSelect: Select
}) {
  const [view, setView] = useState<View>(
    () =>
      views.find((item) => item === localStorage.getItem(stored)) ??
      (window.matchMedia('(max-width: 639px)').matches ? 'agenda' : 'month'),
  )
  const [chosen, setChosen] = useState<string>()
  if (resources.length === 0) return <p>{de.cvNoResources}</p>

  const today = wall(resources[0].timezone, Date.now()).slice(0, 10)
  const date = chosen ?? today
  const known = new Map(resources.map((resource) => [resource.slug, resource]))
  const placed = entries.flatMap((entry): Placed[] => {
    const resource = known.get(entry.slug)
    if (!resource) return []
    const local = (ms: number) => wall(resource.timezone, ms).slice(0, 10)
    // The end is exclusive: a booking until midnight does not occupy the next day.
    const first = local(entry.start_utc * 1000)
    return [{ ...entry, resource, first, last: local(entry.end_utc * 1000 - 1) }]
  })
  const bookable = resources.filter((resource) => resource.resource_id !== null)

  function show(next: View) {
    localStorage.setItem(stored, next)
    setView(next)
  }
  function open(next: string) {
    setChosen(next)
    show('day')
  }
  function step(direction: 1 | -1) {
    setChosen(
      view === 'month'
        ? addMonths(date, direction)
        : add(date, direction * (view === 'week' ? 7 : 1)),
    )
  }
  const title =
    view === 'month'
      ? month(date)
      : view === 'week'
        ? `${german(monday(date))} – ${german(add(monday(date), 6))}`
        : dated(date)
  const found = view === 'day' ? on(placed, date) : []

  return (
    <div className="grid min-w-0 gap-5">
      <fieldset className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
        <legend className="sr-only">{de.cvView}</legend>
        {views.map((item) => (
          <Button
            key={item}
            className="transition-none!"
            variant={item === view ? 'default' : 'outline'}
            aria-pressed={item === view}
            onClick={() => show(item)}
          >
            {de.cvViews[item]}
          </Button>
        ))}
      </fieldset>
      {view === 'agenda' ? (
        <Agenda entries={placed} />
      ) : (
        <>
          <div className="flex min-w-0 flex-wrap items-end gap-2">
            <Button variant="outline" onClick={() => step(-1)}>
              {de.cvPrevious}
            </Button>
            <Button variant="outline" onClick={() => setChosen(undefined)}>
              {de.cvToday}
            </Button>
            <Button variant="outline" onClick={() => step(1)}>
              {de.cvNext}
            </Button>
            <label className="min-w-0">
              {de.cvDate}
              <input
                type="date"
                className={control}
                value={date}
                onChange={(event) => setChosen(event.target.value || undefined)}
              />
            </label>
          </div>
          <h2 aria-live="polite">{title}</h2>
          {view === 'month' && <Month date={date} entries={placed} open={open} />}
          {view === 'week' && <Week date={date} entries={placed} open={open} />}
          {view === 'day' && (
            <>
              {found.length ? <Entries entries={found} /> : <p>{de.cvNoEntries}</p>}
              {bookable.map((resource) => (
                <Slots
                  key={resource.slug}
                  resource={resource}
                  date={date}
                  busy={occupancy}
                  onSelect={onSelect}
                />
              ))}
            </>
          )}
        </>
      )}
      {bookable.length > 0 && <Range bookable={bookable} date={date} onSelect={onSelect} />}
    </div>
  )
}
