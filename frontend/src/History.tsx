import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, type ReactNode, useId, useRef, useState } from 'react'
import { z } from 'zod'
import { api } from './api'
import { Button } from './components/ui/button'
import { de } from './de'
import { useDraft } from './draft'
import { period } from './period'
import type { components } from './schema'

type Schema = components['schemas']
type Resource = Schema['HistoryResource']
type Page = Schema['ReservationPage']
type Booking = Schema['Reservation']
type Field = Schema['FieldView']
type Interval = Schema['LocalInterval']
type Call = () => Promise<{ response: Response; error?: unknown }>
type Code = keyof typeof de.bookErrors
type Errors = Partial<Record<string, Code>>
type Verdict =
  { status: 'ok' } | { status: 'invalid'; errors: Errors } | { status: 'failed'; message: string }
type Notice = { error: boolean; message: string }
type Notify = (notice?: Notice) => void
type Draft = {
  interval: Interval
  purpose: string
  group_id: string | null
  owner_id: string | null
  values: Record<string, string | boolean>
  reason: string
}

const text = {
  title: 'Buchungsverlauf',
  loading: 'Buchungen werden geladen …',
  loadError: 'Buchungen nicht verfügbar. Bitte Zugriff und Verbindung prüfen.',
  none: 'Keine Ressourcen mit Buchungen verfügbar.',
  resource: 'Ressource',
  states: { active: '', inactive: ' (inaktiv)', archived: ' (archiviert)' },
  empty: 'Noch keine Buchungen.',
  cancelled: 'Storniert',
  cancelReason: 'Stornierungsgrund',
  owner: 'Eigentümer',
  ownerless: 'Ohne Eigentümer',
  edit: 'Bearbeiten',
  create: 'Buchung für andere anlegen',
  save: 'Änderung speichern',
  submit: 'Buchung anlegen',
  saved: 'Änderung gespeichert.',
  created: 'Buchung angelegt.',
  cancel: 'Stornieren',
  cancelConfirm: 'Diese Buchung wirklich stornieren? Der Zeitraum wird wieder frei.',
  cancelSubmit: 'Stornierung bestätigen',
  keep: 'Buchung behalten',
  cancelDone: 'Buchung storniert.',
  reason: 'Begründung',
  reasonPast: 'Bei Beginn in der Vergangenheit erforderlich.',
  restored: 'Ein nicht gespeicherter Entwurf wurde wiederhergestellt.',
  reviewed: 'Ich habe den Entwurf geprüft',
  stale: 'Die Angaben wurden seit dem Entwurf geändert. Bitte verwirf den Entwurf.',
  discard: 'Entwurf verwerfen',
  inactiveGroup: 'bisherige Gruppe',
  failed: 'Speichern nicht möglich. Bitte Zugriff und Verbindung prüfen.',
  denied: 'Keine Berechtigung für diese Aktion.',
  missing: 'Die Buchung ist nicht mehr vorhanden.',
  rejected: {
    changed: 'Die Angaben wurden inzwischen geändert. Bitte erneut prüfen.',
    expired: 'Die Buchung hat bereits begonnen und kann nicht mehr geändert werden.',
    cancelled: 'Die Buchung wurde bereits storniert.',
    archived: 'Die Ressource ist archiviert.',
    duplicate: de.bookDuplicate,
  },
}

const historyKey = ['session', 'booking-history']
const reads = {
  gcTime: 0,
  retry: false,
  refetchInterval: 30000,
  networkMode: 'always',
} as const
const itemPath = '/api/v1/resources/{resource_id}/bookings/{booking_id}'
const control = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const check = 'flex min-h-12 items-center gap-3 font-semibold'
const blank: Interval = {
  start_date: '',
  end_date: '',
  start_time: '',
  end_time: '',
  all_day: false,
  open_end: false,
}
const invalid = z.object({
  detail: z.record(z.string(), z.enum(Object.keys(de.bookErrors) as Code[])),
})
const rejected = z.object({
  detail: z.union([
    z.enum(['changed', 'expired', 'cancelled', 'archived', 'duplicate']),
    z.object({
      start_utc: z.number(),
      end_utc: z.number(),
      group: z.string().nullable(),
      kind: z.enum(['timed', 'all_day', 'open']),
    }),
  ]),
})

class SessionExpired extends Error {}

function read<T>({ data, response }: { data?: T; response: Response }): T {
  if (response.status === 401) throw new SessionExpired()
  if (!data) throw new Error(text.loadError)
  return data
}

async function send(call: Call, zone: string): Promise<Verdict> {
  const { response, error } = await call()
  if (response.ok) return { status: 'ok' }
  let message = text.failed
  if (response.status === 401) message = de.expired
  else if (response.status === 403) message = text.denied
  else if (response.status === 404) message = text.missing
  else if (response.status === 409) {
    const parsed = rejected.safeParse(error)
    if (parsed.success) {
      const { detail } = parsed.data
      if (typeof detail === 'string') message = text.rejected[detail]
      else {
        const group = detail.group ? ` · ${detail.group}` : ''
        message = `${de.bookConflict}: ${period({ ...detail, timezone: zone })}${group}`
      }
    }
  } else if (response.status === 422) {
    const parsed = invalid.safeParse(error)
    if (parsed.success) return { status: 'invalid', errors: parsed.data.detail }
  }
  return { status: 'failed', message }
}

// Field errors stay with the form. Other failures are reported outside it, because the refreshed
// history may no longer offer the form at all.
function useWrite(zone: string, onNotice: Notify, done: () => void) {
  const client = useQueryClient()
  const save = useMutation({
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    mutationFn: (call: Call) => send(call, zone),
    onError: () => {
      onNotice({ error: true, message: text.failed })
      client.invalidateQueries({ queryKey: historyKey })
    },
    onSuccess: (verdict) => {
      if (verdict.status === 'invalid') return
      if (verdict.status === 'ok') {
        done()
        client.invalidateQueries({ queryKey: ['discovery'] })
        client.invalidateQueries({ queryKey: ['session', 'calendar'] })
        client.invalidateQueries({ queryKey: ['session', 'bookings'] })
      } else onNotice({ error: true, message: verdict.message })
      client.invalidateQueries({ queryKey: historyKey })
    },
  })
  return {
    pending: save.isPending,
    run: (call: Call) => {
      onNotice()
      save.mutate(call)
    },
    reset: save.reset,
    errors: save.data?.status === 'invalid' ? save.data.errors : undefined,
  }
}

function Labelled({
  label,
  error,
  hint,
  children,
}: {
  label: string
  error?: Code
  hint?: string
  children: (props: {
    id: string
    'aria-invalid': boolean
    'aria-describedby': string | undefined
  }) => ReactNode
}) {
  const id = useId()
  const note = useId()
  return (
    <div className="grid min-w-0 content-start gap-1">
      <label htmlFor={id} className="font-semibold">
        {label}
      </label>
      {children({
        id,
        'aria-invalid': !!error,
        'aria-describedby': error || hint ? note : undefined,
      })}
      {(error || hint) && (
        <p id={note} className={error ? 'text-sm text-destructive' : 'text-sm'}>
          {error ? de.bookErrors[error] : hint}
        </p>
      )}
    </div>
  )
}

function Reason({
  value,
  required,
  hint,
  error,
  onChange,
}: {
  value: string
  required: boolean
  hint?: string
  error?: Code
  onChange: (value: string) => void
}) {
  return (
    <Labelled label={text.reason} error={error} hint={hint}>
      {(props) => (
        <textarea
          {...props}
          className={control}
          rows={2}
          maxLength={2000}
          required={required}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Labelled>
  )
}

function Custom({
  field,
  value,
  error,
  onChange,
}: {
  field: Field
  value: string | boolean | undefined
  error?: Code
  onChange: (value: string | boolean) => void
}) {
  return (
    <Labelled label={field.label} error={error}>
      {(props) => {
        const shared = { ...props, required: field.required, autoComplete: 'off' }
        const input = {
          ...shared,
          className: control,
          value: String(value ?? ''),
          onChange: (event: { target: { value: string } }) => onChange(event.target.value),
        }
        switch (field.kind) {
          case 'checkbox':
            return (
              <input
                {...shared}
                type="checkbox"
                className="size-6"
                checked={value === true}
                onChange={(event) => onChange(event.target.checked)}
              />
            )
          case 'multiline':
            return <textarea {...input} rows={4} />
          case 'dropdown':
            return (
              <select {...input}>
                <option value="">{de.fieldPreviewChoose}</option>
                {field.choices.map((choice) => (
                  <option key={choice} value={choice}>
                    {choice}
                  </option>
                ))}
              </select>
            )
          case 'number':
            return <input {...input} type="number" inputMode="decimal" step="any" />
          case 'text':
            return <input {...input} />
        }
      }}
    </Labelled>
  )
}

// Hidden times are never sent, matching what the form shows.
const normalize = (interval: Interval): Interval => ({
  start_date: interval.start_date,
  end_date: interval.end_date,
  start_time: interval.all_day ? '' : interval.start_time,
  end_time: interval.all_day || interval.open_end ? '' : interval.end_time,
  all_day: interval.all_day,
  open_end: !interval.all_day && interval.open_end,
})

function initialDraft(booking?: Booking): Draft {
  if (!booking)
    return {
      interval: blank,
      purpose: '',
      group_id: null,
      owner_id: null,
      values: {},
      reason: '',
    }
  return {
    interval: booking.interval,
    purpose: booking.purpose,
    group_id: booking.group_id,
    owner_id: booking.owner_id,
    values: Object.fromEntries(
      Object.entries(booking.values).map(([id, value]) => [
        id,
        typeof value === 'boolean' ? value : String(value),
      ]),
    ),
    reason: '',
  }
}

type EditorProps = {
  resource: string
  page: Page
  booking?: Booking
  describedBy?: string
  onNotice: Notify
}

/** A disclosed edit form for one booking, or the managed create form without one. */
function Editor(props: EditorProps) {
  const { page, booking } = props
  const revision = JSON.stringify([
    booking?.version,
    (booking?.fields ?? page.fields).map((field) => [field.id, field.version]),
    page.timezone,
  ])
  // Anything a draft was written against remounts the form, so it is judged afresh.
  return <Form key={revision} revision={revision} {...props} />
}

function Form({
  resource,
  page,
  booking,
  describedBy,
  onNotice,
  revision,
}: EditorProps & { revision: string }) {
  const fields = booking?.fields ?? page.fields
  const draft = useDraft<Draft>(
    page.draft_scope,
    resource,
    booking?.id ?? 'managed',
    revision,
    initialDraft(booking),
  )
  const [open, setOpen] = useState<boolean>()
  // Typing into a recovered draft must neither end the review duty nor hide the form.
  const [review, setReview] = useState<'none' | 'due' | 'done'>('none')
  if (draft.restored && review === 'none') setReview('due')
  // An unchanged retry keeps its request_id so the server can recognise it.
  const attempt = useRef<{ payload: string; id: string }>(undefined)
  const trigger = useRef<HTMLDivElement>(null)
  const panel = useId()
  const shown = open ?? (review !== 'none' || draft.stale)

  function close() {
    draft.clear()
    setOpen(false)
    setReview('none')
    trigger.current?.querySelector('button')?.focus()
  }
  const write = useWrite(page.timezone, onNotice, () => {
    attempt.current = undefined
    close()
    onNotice({ error: false, message: booking ? text.saved : text.created })
  })
  const errors = write.errors ?? {}

  const form = draft.value
  const update = (change: Partial<Draft>) => {
    write.reset()
    draft.setValue({ ...form, ...change })
  }

  const owner = page.owners.find((item) => item.id === form.owner_id)
  const owners: { id: string; label: string }[] =
    booking?.owner_id && !page.owners.some((item) => item.id === booking.owner_id)
      ? [{ id: booking.owner_id, label: booking.owner ?? booking.owner_id }, ...page.owners]
      : page.owners
  const ownerId = owners.find((item) => item.id === form.owner_id)?.id ?? null
  const eligible = owner
    ? page.groups.groups.filter((item) => owner.group_ids.includes(item.id))
    : page.groups.groups
  // An unchanged historical affiliation stays selectable even when no longer offered.
  const groups =
    booking?.group_id &&
    form.owner_id === booking.owner_id &&
    !eligible.some((item) => item.id === booking.group_id)
      ? [
          {
            id: booking.group_id,
            name: `${booking.group ?? booking.group_id} (${text.inactiveGroup})`,
          },
          ...eligible,
        ]
      : eligible
  const groupId = page.groups.enabled
    ? (groups.find((item) => item.id === form.group_id)?.id ?? null)
    : null

  function chooseOwner(id: string) {
    const next = page.owners.find((item) => item.id === id)
    const keeps = !next || (form.group_id !== null && next.group_ids.includes(form.group_id))
    update({ owner_id: id || null, group_id: keeps ? form.group_id : next.default_id })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const values: Schema['Edit']['values'] = {}
    for (const field of fields) {
      const raw = form.values[field.id]
      if (field.kind === 'checkbox') {
        // An untouched, optional checkbox without an earlier answer stays unanswered.
        if (raw !== undefined || field.required) values[field.id] = raw === true
      } else if (typeof raw === 'string' && raw.trim() !== '')
        values[field.id] = field.kind === 'number' ? Number(raw) : raw
    }
    const common = {
      timezone: page.timezone,
      purpose: form.purpose,
      group_id: groupId,
      values,
      versions: Object.fromEntries(fields.map((field) => [field.id, field.version])),
      owner_id: ownerId,
      reason: form.reason,
    }
    const interval = normalize(form.interval)
    if (booking) {
      const unchanged = JSON.stringify(interval) === JSON.stringify(normalize(booking.interval))
      const body = {
        ...common,
        version: booking.version,
        interval: unchanged ? null : interval,
      }
      write.run(() =>
        api.PUT(itemPath, {
          headers: { 'X-Draft-Scope': page.draft_scope },
          params: { path: { resource_id: resource, booking_id: booking.id } },
          body,
        }),
      )
      return
    }
    const body = { ...common, interval }
    const payload = JSON.stringify(body)
    if (attempt.current?.payload !== payload) attempt.current = { payload, id: crypto.randomUUID() }
    const request_id = attempt.current.id
    write.run(() =>
      api.POST('/api/v1/resources/{resource_id}/bookings/managed', {
        headers: { 'X-Draft-Scope': page.draft_scope },
        params: { path: { resource_id: resource } },
        body: { request_id, ...body },
      }),
    )
  }

  function part(name: 'start_date' | 'end_date' | 'start_time' | 'end_time', label: string) {
    return (
      <Labelled label={label} error={errors[name]}>
        {(props) => (
          <input
            {...props}
            className={control}
            autoComplete="off"
            placeholder={name.endsWith('date') ? de.bookDateHint : de.bookTimeHint}
            value={form.interval[name]}
            onChange={(event) =>
              update({ interval: { ...form.interval, [name]: event.target.value } })
            }
          />
        )}
      </Labelled>
    )
  }
  function toggle(name: 'all_day' | 'open_end', label: string) {
    return (
      <label className={check}>
        <input
          type="checkbox"
          className="size-6 shrink-0"
          checked={form.interval[name]}
          onChange={(event) =>
            update({ interval: { ...form.interval, [name]: event.target.checked } })
          }
        />
        {label}
      </label>
    )
  }
  const discard = (
    <Button variant="outline" onClick={close}>
      {text.discard}
    </Button>
  )

  return (
    <>
      <div ref={trigger} className="grid">
        <Button
          variant={booking ? 'outline' : 'default'}
          aria-expanded={shown}
          aria-controls={panel}
          aria-describedby={describedBy}
          onClick={() => {
            onNotice()
            setOpen(!shown)
          }}
        >
          {booking ? text.edit : text.create}
        </Button>
      </div>
      <div id={panel}>
        {shown &&
          (draft.stale ? (
            <div className="grid gap-3">
              <p role="alert">{text.stale}</p>
              {discard}
            </div>
          ) : (
            <form noValidate onSubmit={submit} aria-label={booking ? text.edit : text.create}>
              <fieldset disabled={write.pending} className="grid min-w-0 gap-3 border-0 p-0">
                {review !== 'none' && (
                  <div className="grid gap-1 rounded-lg border border-primary p-3">
                    <p role="status">{text.restored}</p>
                    <label className={check}>
                      <input
                        type="checkbox"
                        className="size-6 shrink-0"
                        checked={review === 'done'}
                        onChange={(event) => setReview(event.target.checked ? 'done' : 'due')}
                      />
                      {text.reviewed}
                    </label>
                  </div>
                )}
                <p>
                  {de.timezone}: {page.timezone}
                </p>
                {page.manager && (
                  <Labelled label={text.owner} error={errors.owner_id}>
                    {(props) => (
                      <select
                        {...props}
                        className={control}
                        value={ownerId ?? ''}
                        onChange={(event) => chooseOwner(event.target.value)}
                      >
                        <option value="">{text.ownerless}</option>
                        {owners.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    )}
                  </Labelled>
                )}
                {toggle('all_day', de.bookAllDay)}
                <div className="grid gap-3 sm:grid-cols-2">
                  {part('start_date', de.bookStartDate)}
                  {!form.interval.all_day && part('start_time', de.bookStartTime)}
                  {part('end_date', de.bookEndDate)}
                  {!form.interval.all_day &&
                    !form.interval.open_end &&
                    part('end_time', de.bookEndTime)}
                </div>
                {!form.interval.all_day && toggle('open_end', de.bookOpenEnd)}
                {page.groups.enabled && (
                  <Labelled label={de.bookGroup} error={errors.group_id}>
                    {(props) => (
                      <select
                        {...props}
                        className={control}
                        value={groupId ?? ''}
                        onChange={(event) => update({ group_id: event.target.value || null })}
                      >
                        <option value="">{de.fieldPreviewChoose}</option>
                        {groups.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.name}
                          </option>
                        ))}
                      </select>
                    )}
                  </Labelled>
                )}
                <Labelled label={de.bookPurpose} error={errors.purpose}>
                  {(props) => (
                    <textarea
                      {...props}
                      className={control}
                      rows={3}
                      maxLength={2000}
                      value={form.purpose}
                      onChange={(event) => update({ purpose: event.target.value })}
                    />
                  )}
                </Labelled>
                {fields.map((field) => (
                  <Custom
                    key={field.id}
                    field={field}
                    value={form.values[field.id]}
                    error={errors[field.id]}
                    onChange={(value) => update({ values: { ...form.values, [field.id]: value } })}
                  />
                ))}
                {page.manager && (
                  <Reason
                    value={form.reason}
                    required={!!booking?.reason_required}
                    hint={booking ? undefined : text.reasonPast}
                    error={errors.reason}
                    onChange={(reason) => update({ reason })}
                  />
                )}
                {write.errors && <p role="alert">{de.bookInvalid}</p>}
                <Button type="submit" disabled={review === 'due'}>
                  {booking ? text.save : text.submit}
                </Button>
                {discard}
              </fieldset>
            </form>
          ))}
      </div>
    </>
  )
}

function Cancel({
  resource,
  page,
  booking,
  describedBy,
  onNotice,
}: {
  resource: string
  page: Page
  booking: Booking
  describedBy: string
  onNotice: Notify
}) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const trigger = useRef<HTMLDivElement>(null)
  const panel = useId()
  const write = useWrite(page.timezone, onNotice, () => {
    setOpen(false)
    onNotice({ error: false, message: text.cancelDone })
  })
  return (
    <>
      <div ref={trigger} className="grid">
        <Button
          variant="outline"
          aria-expanded={open}
          aria-controls={panel}
          aria-describedby={describedBy}
          onClick={() => {
            onNotice()
            write.reset()
            setOpen(!open)
          }}
        >
          {text.cancel}
        </Button>
      </div>
      <div id={panel}>
        {open && (
          <form
            noValidate
            aria-label={text.cancel}
            onSubmit={(event) => {
              event.preventDefault()
              write.run(() =>
                api.POST('/api/v1/resources/{resource_id}/bookings/{booking_id}/cancel', {
                  params: { path: { resource_id: resource, booking_id: booking.id } },
                  body: { version: booking.version, reason },
                }),
              )
            }}
          >
            <fieldset disabled={write.pending} className="grid min-w-0 gap-3 border-0 p-0">
              <p>{text.cancelConfirm}</p>
              <Reason
                value={reason}
                required={booking.reason_required}
                error={write.errors?.reason}
                onChange={(value) => {
                  write.reset()
                  setReason(value)
                }}
              />
              {write.errors && <p role="alert">{de.bookInvalid}</p>}
              <Button type="submit">{text.cancelSubmit}</Button>
              <Button
                variant="outline"
                onClick={() => {
                  setOpen(false)
                  trigger.current?.querySelector('button')?.focus()
                }}
              >
                {text.keep}
              </Button>
            </fieldset>
          </form>
        )}
      </div>
    </>
  )
}

function Item({ resource, page, booking }: { resource: string; page: Page; booking: Booking }) {
  const [notice, setNotice] = useState<Notice>()
  const heading = useId()
  return (
    <li className="grid min-w-0 gap-2 border-t border-border pt-3">
      <h3 id={heading} className="font-semibold">
        {period(booking)}
        {booking.timezone !== page.timezone && ` (${booking.timezone})`}
      </h3>
      {booking.cancelled && <p className="font-semibold">{text.cancelled}</p>}
      {booking.cancel_reason && (
        <p>
          {text.cancelReason}: {booking.cancel_reason}
        </p>
      )}
      {page.manager && (
        <p>
          {text.owner}: {booking.owner ?? text.ownerless}
        </p>
      )}
      {booking.group && <p>{booking.group}</p>}
      <p className="whitespace-pre-wrap">{booking.purpose}</p>
      {booking.fields.map((field) => {
        const value = booking.values[field.id]
        if (value === undefined) return null
        return (
          <p key={field.id}>
            {field.label}: {value === true ? de.bookYes : value === false ? de.bookNo : value}
          </p>
        )
      })}
      {booking.editable && (
        <>
          <Editor
            resource={resource}
            page={page}
            booking={booking}
            describedBy={heading}
            onNotice={setNotice}
          />
          <Cancel
            key={booking.version}
            resource={resource}
            page={page}
            booking={booking}
            describedBy={heading}
            onNotice={setNotice}
          />
        </>
      )}
      {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
    </li>
  )
}

function Reservations({ resource }: { resource: Resource }) {
  const [notice, setNotice] = useState<Notice>()
  const query = useQuery({
    ...reads,
    queryKey: [...historyKey, resource.id],
    queryFn: async ({ signal }) =>
      read(
        await api.GET('/api/v1/resources/{resource_id}/bookings/history', {
          params: { path: { resource_id: resource.id } },
          signal,
          cache: 'no-store',
        }),
      ),
  })
  if (query.isError) return <Failure error={query.error} retry={() => query.refetch()} />
  if (query.isPending) return <p role="status">{text.loading}</p>
  const page = query.data
  return (
    <div className="grid min-w-0 gap-4">
      <h2 className="text-xl font-bold">
        {resource.name}
        {text.states[page.state]} · {page.timezone}
      </h2>
      {page.manager && page.state === 'active' && (
        <Editor resource={resource.id} page={page} onNotice={setNotice} />
      )}
      {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
      {page.bookings.length === 0 ? (
        <p>{text.empty}</p>
      ) : (
        <ul className="grid gap-4">
          {page.bookings.map((booking) => (
            <Item key={booking.id} resource={resource.id} page={page} booking={booking} />
          ))}
        </ul>
      )}
    </div>
  )
}

function Failure({ error, retry }: { error: Error; retry: () => void }) {
  if (error instanceof SessionExpired)
    return (
      <div className="grid gap-3">
        <p role="alert">{de.expired}</p>
        <form action="/login" method="get">
          <Button type="submit">{de.login}</Button>
        </form>
      </div>
    )
  return (
    <p role="alert">
      {text.loadError} <Button onClick={retry}>{de.check}</Button>
    </p>
  )
}

function Resources() {
  const [chosen, setChosen] = useState<string>()
  const query = useQuery({
    ...reads,
    queryKey: historyKey,
    queryFn: async ({ signal }) =>
      read(await api.GET('/api/v1/booking-history/resources', { signal, cache: 'no-store' })),
  })
  if (query.isError) return <Failure error={query.error} retry={() => query.refetch()} />
  if (query.isPending) return <p role="status">{text.loading}</p>
  const resources = query.data
  const resource = resources.find((item) => item.id === chosen) ?? resources.at(0)
  if (!resource) return <p>{text.none}</p>
  return (
    <>
      {resources.length > 1 && (
        <label className="font-semibold">
          {text.resource}
          <select
            className={control}
            value={resource.id}
            onChange={(event) => setChosen(event.target.value)}
          >
            {resources.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
                {text.states[item.state]}
              </option>
            ))}
          </select>
        </label>
      )}
      <Reservations key={resource.id} resource={resource} />
    </>
  )
}

export function History() {
  return (
    <main className="mx-auto my-6 w-11/12 max-w-3xl space-y-4">
      <title>{`${text.title} · Resource Booking`}</title>
      <a href="/">{de.home}</a>
      <h1 className="text-2xl font-bold">{text.title}</h1>
      <section className="panel grid min-w-0 gap-4 wrap-anywhere">
        <Resources />
      </section>
    </main>
  )
}
