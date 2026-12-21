import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from './api'
import { BookingPanel } from './Bookings'
import { CalendarViews } from './CalendarViews'
import { Button } from './components/ui/button'
import { de } from './de'
import type { components } from './schema'

type Schema = components['schemas']
type Filters = Schema['CalendarFilters']
const key = ['session', 'calendar']
const all: Filters = { resource: null, group: null, mine: false }
function Schedule({ page }: { page: Schema['CalendarPage'] }) {
  const client = useQueryClient()
  const [selection, select] = useState<{
    resource: Schema['CalendarResource']
    interval: Schema['LocalInterval']
  }>()
  const [visitor, setVisitor] = useState(all)
  const save = useMutation({
    retry: false,
    gcTime: 0,
    networkMode: 'always',
    mutationFn: async (body: Filters) => {
      const { response } = await api.PUT('/api/v1/calendar/filters', { body })
      if (!response.ok) throw new Error(de.calendarError)
    },
    onSettled: () => client.invalidateQueries({ queryKey: key }),
  })
  const filters = save.isPending ? save.variables : (page.filters ?? visitor)
  const groups = new Set(page.entries.map((e) => e.group).filter((g) => g !== null))
  const resources = page.resources.filter((r) => !filters.resource || filters.resource === r.slug)
  const entries = page.entries.filter(
    (e) =>
      (!filters.resource || e.slug === filters.resource) &&
      (!filters.group || e.group === filters.group) &&
      (!filters.mine || e.mine),
  )
  function update(change: Partial<Filters>) {
    const next = { ...filters, ...change }
    if (page.filters) save.mutate(next)
    else setVisitor(next)
  }
  const selected = selection?.resource
  if (
    selection &&
    selected?.resource_id &&
    page.resources.some(
      (r) => r.resource_id === selected.resource_id && r.timezone === selected.timezone,
    )
  )
    return (
      <section className="panel grid gap-4">
        <Button variant="outline" onClick={() => select(undefined)}>
          {de.calendarBack}
        </Button>
        <h2>
          {selected.name} · {selected.timezone}
        </h2>
        <BookingPanel
          id={selected.resource_id}
          zone={selected.timezone}
          initial={selection.interval}
        />
      </section>
    )
  return (
    <section className="panel grid min-w-0 gap-4 wrap-anywhere">
      <fieldset className="grid min-w-0 gap-3 sm:grid-cols-2" disabled={save.isPending}>
        {page.resources.length > 1 && (
          <label>
            {de.calendarResource}
            <select
              className="block w-full min-h-12 rounded-lg border"
              value={filters.resource ?? ''}
              onChange={(e) => update({ resource: e.target.value || null })}
            >
              <option value="">{de.calendarAll}</option>
              {page.resources.map((r) => (
                <option key={r.slug} value={r.slug}>
                  {r.name} · {r.slug}
                </option>
              ))}
            </select>
          </label>
        )}
        {groups.size > 0 && (
          <label>
            {de.calendarGroup}
            <select
              className="block w-full min-h-12 rounded-lg border"
              value={filters.group ?? ''}
              onChange={(e) => update({ group: e.target.value || null })}
            >
              <option value="">{de.calendarAll}</option>
              {[...groups].sort().map((g) => (
                <option key={g}>{g}</option>
              ))}
            </select>
          </label>
        )}
        {page.filters && (
          <label className="flex min-h-12 items-center gap-2">
            <input
              type="checkbox"
              checked={filters.mine}
              onChange={(e) => update({ mine: e.target.checked })}
            />
            {de.calendarMine}
          </label>
        )}
      </fieldset>
      {save.isError && <p role="alert">{de.calendarError}</p>}
      <CalendarViews
        resources={resources}
        entries={entries}
        occupancy={page.entries}
        onSelect={(resource, interval) => select({ resource, interval })}
      />
    </section>
  )
}
export function Calendar() {
  const query = useQuery({
    queryKey: key,
    gcTime: 0,
    retry: false,
    networkMode: 'always',
    refetchInterval: 30000,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET('/api/v1/calendar', { signal, cache: 'no-store' })
      if (!data) throw new Error(de.discoveryError)
      return data
    },
  })
  return (
    <main className="mx-auto my-6 w-11/12 max-w-5xl space-y-4">
      <title>{`${de.calendar} · Resource Booking`}</title>
      <a href="/">{de.home}</a>
      <h1>{de.calendar}</h1>
      {query.isError ? (
        <p role="alert">
          {de.discoveryError}
          <Button onClick={() => query.refetch()}>{de.check}</Button>
        </p>
      ) : query.isPending ? (
        <p role="status">{de.discoveryLoading}</p>
      ) : (
        <Schedule page={query.data} />
      )}
    </main>
  )
}
