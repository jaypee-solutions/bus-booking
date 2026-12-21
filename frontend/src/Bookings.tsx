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
type Page = Schema['BookingPage']
type Booking = Schema['BookingView']
type Body = Schema['NewBooking']
type Field = Schema['FieldView']

const path = '/api/v1/resources/{resource_id}/bookings'
const control = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const check = 'flex min-h-12 items-center gap-3 font-semibold'
const code = z.enum(Object.keys(de.bookErrors) as (keyof typeof de.bookErrors)[])
const invalid = z.object({ detail: z.record(z.string(), code) })
const rejected = z.object({
  detail: z.union([
    z.enum(['changed', 'duplicate']),
    z.object({
      start_utc: z.number(),
      end_utc: z.number(),
      group: z.string().nullable(),
      kind: z.enum(['timed', 'all_day', 'open']),
    }),
  ]),
})

type Rejected = z.infer<typeof rejected>['detail']
type Errors = z.infer<typeof invalid>['detail']
type Verdict =
  | { status: 'ok'; booking: Booking }
  | { status: 'rejected'; detail: Rejected }
  | { status: 'invalid'; errors: Errors }
  | { status: 'failed' }

function Labelled({
  label,
  error,
  children,
}: {
  label: string
  error?: keyof typeof de.bookErrors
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
      {children({ id, 'aria-invalid': !!error, 'aria-describedby': error ? note : undefined })}
      {error && (
        <p id={note} className="text-sm text-destructive">
          {de.bookErrors[error]}
        </p>
      )}
    </div>
  )
}

function Custom({
  field,
  value,
  error,
  onChange,
}: {
  field: Field
  value: string | boolean
  error?: keyof typeof de.bookErrors
  onChange: (value: string | boolean) => void
}) {
  const typed = (event: { target: { value: string } }) => onChange(event.target.value)
  return (
    <Labelled label={field.label} error={error}>
      {(props) => {
        const shared = { ...props, required: field.required, autoComplete: 'off' }
        const text = { ...shared, className: control, value: value as string, onChange: typed }
        switch (field.kind) {
          case 'checkbox':
            return (
              <input
                {...shared}
                type="checkbox"
                className="size-6"
                checked={value as boolean}
                onChange={(event) => onChange(event.target.checked)}
              />
            )
          case 'multiline':
            return <textarea {...text} rows={4} />
          case 'dropdown':
            return (
              <select {...text}>
                <option value="">{de.fieldPreviewChoose}</option>
                {field.choices.map((choice) => (
                  <option key={choice} value={choice}>
                    {choice}
                  </option>
                ))}
              </select>
            )
          case 'number':
            return <input {...text} type="number" inputMode="decimal" step="any" />
          case 'text':
            return <input {...text} />
        }
      }}
    </Labelled>
  )
}

const blank = {
  start_date: '',
  end_date: '',
  start_time: '',
  end_time: '',
  all_day: false,
  open_end: false,
}

function Form({ id, page, initial }: { id: string; page: Page; initial?: typeof blank }) {
  const client = useQueryClient()
  const revision = JSON.stringify([
    page.timezone,
    page.fields.map((f) => [f.id, f.version]),
    page.groups.enabled,
  ])
  const draft = useDraft<{
    interval: typeof blank
    purpose: string
    group?: string
    values: Record<string, string | boolean>
  }>(page.draft_scope, id, 'create', revision, {
    interval: initial ?? blank,
    purpose: '',
    values: page.default_values,
  })
  const { interval, purpose, group, values } = draft.value
  const [review, setReview] = useState<'new' | 'due' | 'done'>('new')
  if (draft.restored && review === 'new') setReview('due')
  const [done, setDone] = useState<Booking>()
  // An unchanged retry keeps its request_id so the server can recognise it.
  const attempt = useRef<{ payload: string; id: string }>(undefined)
  const save = useMutation({
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    mutationFn: async (body: Body): Promise<Verdict> => {
      const { response, data, error } = await api.POST(path, {
        headers: { 'X-Draft-Scope': page.draft_scope },
        params: { path: { resource_id: id } },
        body,
      })
      if (data) return { status: 'ok', booking: data }
      if (response.status === 409) {
        const parsed = rejected.safeParse(error)
        if (parsed.success) return { status: 'rejected', detail: parsed.data.detail }
      }
      if (response.status === 422) {
        const parsed = invalid.safeParse(error)
        if (parsed.success) return { status: 'invalid', errors: parsed.data.detail }
      }
      return { status: 'failed' }
    },
    onSuccess: (verdict) => {
      if (verdict.status === 'invalid') return
      if (verdict.status === 'rejected') {
        if (verdict.detail === 'duplicate') attempt.current = undefined
        else if (verdict.detail !== 'changed') return
      }
      if (verdict.status === 'ok') {
        attempt.current = undefined
        draft.clear()
        setReview('new')
        setDone(verdict.booking)
        client.invalidateQueries({ queryKey: ['discovery'] })
        client.invalidateQueries({ queryKey: ['session', 'calendar'] })
      }
      client.invalidateQueries({ queryKey: ['session', 'bookings', id] })
    },
  })
  const verdict: Verdict | undefined = save.isError ? { status: 'failed' } : save.data
  const errors: Errors = verdict?.status === 'invalid' ? verdict.errors : {}
  const choice = group ?? page.groups.default_id
  const chosen = page.groups.enabled
    ? (page.groups.groups.find((item) => item.id === choice)?.id ?? null)
    : null
  const value = (field: Field) =>
    field.kind === 'checkbox' ? values[field.id] === true : String(values[field.id] ?? '')

  function edit(change: Partial<typeof draft.value>) {
    save.reset()
    setDone(undefined)
    draft.setValue({ ...draft.value, ...change })
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    if (review === 'due' || draft.stale) return
    setDone(undefined)
    const sent: Body['values'] = {}
    for (const field of page.fields) {
      const raw = value(field)
      if (typeof raw === 'boolean') sent[field.id] = raw
      else if (raw.trim() !== '') sent[field.id] = field.kind === 'number' ? Number(raw) : raw
    }
    const body = {
      timezone: page.timezone,
      interval: {
        ...interval,
        start_time: interval.all_day ? '' : interval.start_time,
        end_time: interval.all_day || interval.open_end ? '' : interval.end_time,
        open_end: !interval.all_day && interval.open_end,
      },
      purpose,
      group_id: chosen,
      values: sent,
      versions: Object.fromEntries(page.fields.map((field) => [field.id, field.version])),
    }
    const payload = JSON.stringify(body)
    if (attempt.current?.payload !== payload) attempt.current = { payload, id: crypto.randomUUID() }
    save.mutate({ request_id: attempt.current.id, ...body })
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
            value={interval[name]}
            onChange={(event) => edit({ interval: { ...interval, [name]: event.target.value } })}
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
          checked={interval[name]}
          onChange={(event) => edit({ interval: { ...interval, [name]: event.target.checked } })}
        />
        {label}
      </label>
    )
  }
  const conflict =
    verdict?.status === 'rejected' && typeof verdict.detail === 'object' ? verdict.detail : null
  return (
    <form noValidate onSubmit={submit}>
      {draft.stale ? (
        <p role="alert">{de.staleDraft}</p>
      ) : (
        review === 'due' && <p role="status">{de.restored}</p>
      )}
      <Button
        type="button"
        disabled={save.isPending}
        variant="outline"
        onClick={() => {
          draft.clear()
          setReview('new')
          save.reset()
          setDone(undefined)
        }}
      >
        {de.discard}
      </Button>
      <fieldset
        disabled={save.isPending || draft.stale}
        className="grid min-w-0 gap-3 border-0 p-0"
      >
        <p>
          {de.timezone}: {page.timezone}
        </p>
        {toggle('all_day', de.bookAllDay)}
        <div className="grid gap-3 sm:grid-cols-2">
          {part('start_date', de.bookStartDate)}
          {!interval.all_day && part('start_time', de.bookStartTime)}
          {part('end_date', de.bookEndDate)}
          {!interval.all_day && !interval.open_end && part('end_time', de.bookEndTime)}
        </div>
        {!interval.all_day && toggle('open_end', de.bookOpenEnd)}
        {page.groups.enabled && (
          <Labelled label={de.bookGroup} error={errors.group_id}>
            {(props) => (
              <select
                {...props}
                className={control}
                value={chosen ?? ''}
                onChange={(event) => edit({ group: event.target.value })}
              >
                <option value="">{de.fieldPreviewChoose}</option>
                {page.groups.groups.map((item) => (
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
              value={purpose}
              onChange={(event) => edit({ purpose: event.target.value })}
            />
          )}
        </Labelled>
        {page.fields.map((field) => (
          <Custom
            key={field.id}
            field={field}
            value={value(field)}
            error={errors[field.id]}
            onChange={(next) => edit({ values: { ...values, [field.id]: next } })}
          />
        ))}
        {verdict?.status === 'invalid' && <p role="alert">{de.bookInvalid}</p>}
        {verdict?.status === 'failed' && <p role="alert">{de.bookFailed}</p>}
        {verdict?.status === 'rejected' && (
          <p role="alert">
            {conflict
              ? `${de.bookConflict}: ${period({ ...conflict, timezone: page.timezone })}${conflict.group ? ` · ${conflict.group}` : ''}`
              : verdict.detail === 'changed'
                ? de.bookChanged
                : de.bookDuplicate}
          </p>
        )}
        {done && (
          <p role="status">
            {de.bookConfirmed}: {period(done)}
          </p>
        )}
        {review === 'due' && (
          <Button type="button" onClick={() => setReview('done')}>
            {de.review}
          </Button>
        )}
        <Button type="submit" disabled={review === 'due'}>
          {de.bookSubmit}
        </Button>
      </fieldset>
    </form>
  )
}

function Own({ bookings, zone }: { bookings: Booking[]; zone: string }) {
  return (
    <div className="grid gap-2">
      <h2>{de.bookOwn}</h2>
      {bookings.length === 0 ? (
        <p>{de.bookNone}</p>
      ) : (
        <ul className="grid gap-3">
          {bookings.map((booking) => (
            <li key={booking.id} className="border-t border-border pt-3">
              <p className="font-semibold">
                {period(booking)}
                {booking.timezone !== zone && ` (${booking.timezone})`}
              </p>
              {booking.group && <p>{booking.group}</p>}
              <p className="whitespace-pre-wrap">{booking.purpose}</p>
              {booking.answers.map((answer, index) => (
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
      )}
    </div>
  )
}

export function BookingPanel({
  id,
  zone,
  initial,
}: {
  id: string
  zone: string
  initial?: typeof blank
}) {
  const query = useQuery({
    queryKey: ['session', 'bookings', id, zone],
    gcTime: 0,
    retry: false,
    networkMode: 'always',
    refetchInterval: 30000,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(path, {
        params: { path: { resource_id: id } },
        signal,
        cache: 'no-store',
      })
      if (!data) throw new Error(de.bookLoadError)
      return data
    },
  })
  if (query.isError)
    return (
      <p role="alert">
        {de.bookLoadError} <Button onClick={() => query.refetch()}>{de.check}</Button>
      </p>
    )
  if (query.isPending) return <p role="status">{de.bookLoading}</p>
  const page = query.data
  return (
    <div className="grid min-w-0 gap-5 wrap-anywhere">
      <Form key={page.draft_scope} id={id} page={page} initial={initial} />
      <Own bookings={page.bookings} zone={page.timezone} />
    </div>
  )
}

export function Bookings({ id, zone }: { id: string; zone: string }) {
  const [open, setOpen] = useState(false)
  const panel = useId()
  return (
    <section className="panel grid gap-4">
      <Button aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
        {de.book}
      </Button>
      <div id={panel}>{open && <BookingPanel id={id} zone={zone} />}</div>
    </section>
  )
}
