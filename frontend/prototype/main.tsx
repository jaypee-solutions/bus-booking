import { zodResolver } from '@hookform/resolvers/zod'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { createRootRoute, createRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import { ArrowLeft, ArrowRight, Bus, CalendarCheck, DoorOpen } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { Button } from '../src/components/ui/button'
import { de as t } from './de'
import './design.css'

// Compare agenda, next available slot and form-first booking at /prototype/?variant=A|B|C.
const variants = ['A', 'B', 'C'] as const
const root = createRootRoute()
const review = createRoute({
  getParentRoute: () => root,
  path: '/',
  validateSearch: z.object({ variant: z.enum(variants).catch('A') }),
  component: Prototype,
})
const router = createRouter({ routeTree: root.addChildren([review]), basepath: '/prototype' })
declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router
  }
}
const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
type Scenario = keyof typeof t.scenarios
type Resource = 'vehicle' | 'room'
const inventory: Resource[] = ['vehicle', 'room']
const hours = ['09:00', '10:00', '11:00', '12:00', '13:00']
type Slot = { start: string; end: string }
const occupied = { start: '10:00', end: '11:00' }
const slots = hours.slice(1).map((end, i) => ({ start: hours[i], end }))
function overlaps(a: Slot, b: Slot) {
  return a.start < b.end && b.start < a.end
}
function Prototype() {
  const { variant } = review.useSearch()
  const index = variants.indexOf(variant)
  const [scenario, setScenario] = useState<Scenario>('single')
  function change(value: Scenario) {
    client.clear()
    setScenario(value)
  }
  function cycle(step: number) {
    void router.navigate({
      to: '/',
      search: { variant: variants[(index + step + 3) % 3] },
      replace: true,
      resetScroll: false,
    })
  }
  useEffect(() => {
    function key(event: KeyboardEvent) {
      if (
        event.target instanceof HTMLElement &&
        event.target.closest('input,textarea,select,[contenteditable]')
      )
        return
      if (event.altKey || event.metaKey || event.ctrlKey) return
      if (event.key === 'ArrowRight') cycle(1)
      if (event.key === 'ArrowLeft') cycle(-1)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  return (
    <main className="mx-auto max-w-4xl space-y-6 px-4 pt-5 pb-32 sm:px-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xl font-bold">
            <CalendarCheck aria-hidden />
            Resource Booking
          </div>
          <p className="text-muted">{t.demo}</p>
        </div>
        <label>
          {t.scenario}
          <select
            aria-label={t.scenario}
            value={scenario}
            onChange={(e) => change(e.target.value as Scenario)}
          >
            {Object.entries(t.scenarios).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </header>
      <Journey key={scenario} scenario={scenario} variant={variant} change={change} />
      <aside className="fixed bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-1 whitespace-nowrap rounded-full bg-foreground p-2 text-white shadow-xl">
        <Button aria-label={t.previous} onClick={() => cycle(-1)}>
          <ArrowLeft aria-hidden />
        </Button>
        <span aria-live="polite" className="px-2">
          {t.variants[index]}
        </span>
        <Button aria-label={t.next} onClick={() => cycle(1)}>
          <ArrowRight aria-hidden />
        </Button>
      </aside>
    </main>
  )
}
function Journey({
  scenario,
  variant,
  change,
}: {
  scenario: Scenario
  variant: string
  change: (s: Scenario) => void
}) {
  const multiple = scenario === 'many' || scenario === 'admin'
  const guest = scenario === 'visitor'
  const [screen, setScreen] = useState<keyof typeof t.nav>(
    guest ? 'home' : multiple ? 'resources' : 'calendar',
  )
  const [resource, setResource] = useState<Resource>('vehicle')
  const [entry, setEntry] = useState<Slot>()
  const [bookings, setBookings] = useState<(Slot & { resource: Resource; purpose: string })[]>([])
  const [confirmed, setConfirmed] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const query = useQuery({
    queryKey: ['examples', scenario],
    enabled: scenario !== 'loading',
    queryFn: async () => {
      if (scenario === 'error') throw new Error(t.error)
      if (scenario === 'empty' || scenario === 'denied') return []
      return multiple ? inventory : inventory.slice(0, 1)
    },
  })
  function go(next: typeof screen, slot?: Slot) {
    setScreen(next)
    setEntry(slot)
    setConfirmed(false)
    requestAnimationFrame(() => heading.current?.focus())
  }
  if (query.isPending)
    return (
      <h1>
        <span role="status">{t.loading}</span>
      </h1>
    )
  if (query.isError)
    return (
      <div>
        <h1>{t.error}</h1>
        <Button onClick={() => change('single')}>{t.retry}</Button>
      </div>
    )
  if (!query.data.length) return <h1>{scenario === 'denied' ? t.denied : t.empty}</h1>
  const pages: (typeof screen)[] = ['home']
  if (!guest) {
    if (multiple) pages.push('resources')
    pages.push('calendar', 'mine')
    if (scenario === 'manager' || scenario === 'admin') pages.push('admin')
  }
  const busy = [occupied, ...bookings.filter((item) => item.resource === resource)]
  const props = { busy, open: (slot: Slot) => go('calendar', slot) }
  const form = (
    <Booking
      key={resource}
      resource={resource}
      slot={entry}
      scenario={scenario}
      busy={busy}
      save={(values) => {
        setBookings([...bookings, { ...values, resource }])
        setConfirmed(true)
        requestAnimationFrame(() => heading.current?.focus())
      }}
    />
  )
  return (
    <>
      <nav className="flex flex-wrap gap-1">
        {pages.map((page) => (
          <button
            type="button"
            key={page}
            aria-current={page === screen ? 'page' : undefined}
            onClick={() => go(page)}
          >
            {t.nav[page]}
          </button>
        ))}
      </nav>
      <section className="panel space-y-5">
        <h1 ref={heading} tabIndex={-1}>
          {screen === 'calendar' ? t[resource] : screen === 'resources' ? t.choose : t.nav[screen]}
        </h1>
        {screen === 'home' && (
          <>
            <h2>{t.vehicle}</h2>
            {guest ? (
              <>
                <p>{t.public}</p>
                <Button onClick={() => change('single')}>{t.login}</Button>
              </>
            ) : (
              <Button onClick={() => go(multiple ? 'resources' : 'calendar')}>{t.book}</Button>
            )}
          </>
        )}
        {screen === 'resources' && (
          <div className="grid gap-3 sm:grid-cols-2">
            {query.data.map((id) => (
              <Button
                variant="outline"
                className="min-h-24"
                key={id}
                onClick={() => {
                  setResource(id)
                  go('calendar')
                }}
              >
                {id === 'vehicle' ? <Bus aria-hidden /> : <DoorOpen aria-hidden />}
                {t[id]}
              </Button>
            ))}
          </div>
        )}
        {screen === 'admin' && (
          <>
            <h2>{t.manage}</h2>
            {query.data.map((id) => (
              <p key={id}>{t[id]}</p>
            ))}
            {scenario === 'admin' && <h2>{t.users}</h2>}
          </>
        )}
        {screen === 'mine' &&
          (bookings.length ? (
            bookings.map((b) => (
              <p key={b.resource + b.start}>
                {t[b.resource]} · {t.day} · {b.start}–{b.end} · {b.purpose}
              </p>
            ))
          ) : (
            <p>{t.noBookings}</p>
          ))}
        {screen === 'calendar' && (
          <>
            <p className="text-muted">
              {t.day} · {t.zone}
            </p>
            {confirmed ? (
              <>
                <p role="status">
                  {t.success} · {bookings.at(-1)?.start}–{bookings.at(-1)?.end}
                </p>
                <Button onClick={() => go('calendar')}>{t.back}</Button>
              </>
            ) : entry ? (
              <>
                {form}
                <Button variant="outline" onClick={() => go('calendar')}>
                  {t.back}
                </Button>
              </>
            ) : variant === 'A' ? (
              <Agenda {...props} />
            ) : variant === 'B' ? (
              <Quick {...props} />
            ) : (
              <div className="grid gap-6 md:grid-cols-[2fr_1fr]">
                {form}
                <Agenda {...props} manual={false} />
              </div>
            )}
          </>
        )}
      </section>
    </>
  )
}
type CalendarProps = { busy: Slot[]; open: (slot: Slot) => void }
function Agenda({ busy, open, manual = true }: CalendarProps & { manual?: boolean }) {
  return (
    <div className="grid gap-3">
      <h2>{t.book}</h2>
      {slots.map((slot) => {
        const label = `${slot.start}–${slot.end}`
        return busy.some((b) => overlaps(b, slot)) ? (
          <p key={label} className="rounded-xl bg-background px-5 py-3 text-center text-muted">
            {label} · {t.busy}
          </p>
        ) : (
          <Button key={label} variant="outline" onClick={() => open(slot)}>
            {label} · {t.free}
          </Button>
        )
      })}
      {manual && <Button onClick={() => open({ start: '', end: '' })}>{t.manual}</Button>}
    </div>
  )
}
function Quick(props: CalendarProps) {
  const first = slots.find((s) => !props.busy.some((b) => overlaps(b, s)))
  return (
    <>
      {first && (
        <div className="space-y-4 rounded-2xl bg-accent p-6">
          <h2>{t.suggest}</h2>
          <Button className="text-2xl" onClick={() => props.open(first)}>
            {first.start}–{first.end}
          </Button>
        </div>
      )}
      <Button variant="outline" onClick={() => props.open({ start: '', end: '' })}>
        {t.manual}
      </Button>
      <details>
        <summary className="min-h-12 cursor-pointer py-3">{t.other}</summary>
        <Agenda {...props} manual={false} />
      </details>
    </>
  )
}
const required = z.string().trim().min(1, t.required)
const schema = z
  .object({
    start: required,
    end: required,
    purpose: required,
    group: required,
    driver: required.optional(),
  })
  .refine((v) => !v.start || !v.end || v.start < v.end, { path: ['end'], message: t.order })
type Values = z.infer<typeof schema>
function Booking({
  slot,
  resource,
  scenario,
  busy,
  save,
}: {
  slot?: Slot
  resource: Resource
  scenario: Scenario
  busy: Slot[]
  save: (v: Values) => void
}) {
  const {
    register,
    handleSubmit,
    formState: { errors },
    setError,
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { ...slot, driver: resource === 'vehicle' ? 'Alex Beispiel' : undefined },
  })
  const [expired, setExpired] = useState(false)
  const [simulate, setSimulate] = useState(scenario === 'expired' || scenario === 'conflict')
  const [taken, setTaken] = useState<Slot>()
  if (expired)
    return (
      <>
        <p role="alert">{t.expired}</p>
        <Button autoFocus onClick={() => setExpired(false)}>
          {t.login}
        </Button>
      </>
    )
  function submit(values: Values) {
    if (simulate && scenario === 'expired') {
      setExpired(true)
      setSimulate(false)
      return
    }
    if (simulate || busy.some((b) => overlaps(b, values)) || (taken && overlaps(taken, values))) {
      if (simulate) {
        setTaken(values)
        setSimulate(false)
      }
      setError('start', { message: t.conflict }, { shouldFocus: true })
      return
    }
    save(values)
  }
  function field(name: 'start' | 'end' | 'purpose' | 'driver', type = 'text') {
    return (
      <label>
        {t[name]}
        <input
          type={type}
          {...register(name)}
          aria-invalid={!!errors[name]}
          aria-describedby={errors[name] ? name : undefined}
        />
        {errors[name] && (
          <small role="alert" id={name}>
            {errors[name]?.message}
          </small>
        )}
      </label>
    )
  }
  return (
    <form className="grid gap-4" noValidate autoComplete="off" onSubmit={handleSubmit(submit)}>
      <h2>{t.manual}</h2>
      <div className="grid grid-cols-2 gap-3">
        {field('start', 'time')}
        {field('end', 'time')}
      </div>
      <label>
        {t.group}
        <select {...register('group')}>
          <option>{t.club}</option>
          <option>{t.school}</option>
        </select>
      </label>
      {resource === 'vehicle' && field('driver')}
      {field('purpose')}
      <Button type="submit">{t.confirm}</Button>
    </form>
  )
}
if (import.meta.env.DEV)
  createRoot(document.getElementById('root') as HTMLElement).render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
