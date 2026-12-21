import { de } from './de'
import type { components } from './schema'

type Interval = Pick<
  components['schemas']['BookingView'],
  'kind' | 'timezone' | 'start_utc' | 'end_utc'
>

const zones = new Map<string, { day: Intl.DateTimeFormat; time: Intl.DateTimeFormat }>()

function formats(timeZone: string) {
  let value = zones.get(timeZone)
  if (!value) {
    value = {
      day: new Intl.DateTimeFormat('de-DE', { timeZone, dateStyle: 'medium' }),
      time: new Intl.DateTimeFormat('de-DE', { timeZone, dateStyle: 'medium', timeStyle: 'short' }),
    }
    zones.set(timeZone, value)
  }
  return value
}

export function period({ kind, start_utc, end_utc, timezone }: Interval) {
  const { day, time } = formats(timezone)
  const start = start_utc * 1000
  if (kind === 'timed') return `${time.format(start)} – ${time.format(end_utc * 1000)}`
  // Midnight is exclusive: show the final occupied local date, even on a clock change.
  const last = day.format(end_utc * 1000 - 1)
  if (kind === 'open') return `${time.format(start)} – ${last} · ${de.bookOpenEnd}`
  const first = day.format(start)
  return `${first === last ? first : `${first} – ${last}`} · ${de.bookAllDay}`
}
