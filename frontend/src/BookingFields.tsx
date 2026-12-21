import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, type ReactElement, useId, useState } from 'react'
import { z } from 'zod'
import { api } from './api'
import { Button } from './components/ui/button'
import { de } from './de'
import type { components } from './schema'

type View = components['schemas']['FieldView']
type Input = Required<components['schemas']['FieldInput']>
type Kind = View['kind']
type Scope = 'type' | 'resource'
type Outcome = 'ok' | 'conflict' | 'invalid' | 'failed'
type Call = () => Promise<{ response: Response }>
type Run = (call: Call, done?: (result: Outcome) => void) => void
type Values = Record<string, string | boolean>
type Verdict =
  | { status: 'ok' }
  | { status: 'stale' }
  | { status: 'failed' }
  | { status: 'invalid'; errors: Record<string, 'required' | 'invalid'> }

const listPath = '/api/v1/fields/{scope}/{target_id}'
const itemPath = '/api/v1/fields/{scope}/{target_id}/{field_id}'
const approvalPath = '/api/v1/resources/{resource_id}/field-approval/{field_id}'
const previewPath = '/api/v1/resources/{resource_id}/field-preview'

const control = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const check = 'flex min-h-12 items-center gap-3 font-semibold'
const kinds = Object.keys(de.fieldKinds) as Kind[]
const visibilities = Object.keys(de.fieldVisibilities) as View['visibility'][]
const bounded: Record<Kind, boolean> = {
  text: true,
  multiline: true,
  number: true,
  checkbox: false,
  dropdown: false,
}
const blank: Input = {
  label: '',
  kind: 'text',
  required: false,
  personal: true,
  visibility: 'restricted',
  choices: [],
  minimum: null,
  maximum: null,
}
const invalid = z.object({ detail: z.record(z.string(), z.enum(['required', 'invalid'])) })

function outcome(response: Response): Outcome {
  if (response.ok) return 'ok'
  if (response.status === 409) return 'conflict'
  if (response.status === 422) return 'invalid'
  return 'failed'
}

// Blank bounds are sent as null; the server rejects out-of-range values.
const bound = (raw: string) => (raw.trim() === '' ? null : Number(raw))

function FieldForm({
  legend,
  initial,
  onSubmit,
  onCancel,
}: {
  legend: string
  initial: Input
  onSubmit: (input: Input) => void
  onCancel?: () => void
}) {
  const [label, setLabel] = useState(initial.label)
  const [kind, setKind] = useState<Kind>(initial.kind)
  const [required, setRequired] = useState(initial.required)
  const [personal, setPersonal] = useState(initial.personal)
  const [visibility, setVisibility] = useState(initial.visibility)
  const [choices, setChoices] = useState(initial.choices.join('\n'))
  const [minimum, setMinimum] = useState(String(initial.minimum ?? ''))
  const [maximum, setMaximum] = useState(String(initial.maximum ?? ''))
  const limits = de.fieldBounds[kind === 'number' ? 'number' : 'length']
  function submit(event: FormEvent) {
    event.preventDefault()
    const limited = bounded[kind]
    onSubmit({
      label: label.trim(),
      kind,
      required,
      personal,
      visibility,
      choices:
        kind === 'dropdown'
          ? choices
              .split('\n')
              .map((line) => line.trim())
              .filter(Boolean)
          : [],
      minimum: limited ? bound(minimum) : null,
      maximum: limited ? bound(maximum) : null,
    })
  }
  return (
    <form noValidate onSubmit={submit}>
      <fieldset className="grid min-w-0 gap-3 border-t border-border pt-3">
        <legend className="max-w-full break-all font-bold">{legend}</legend>
        <label className="block font-semibold">
          {de.fieldLabel}
          <input
            className={control}
            maxLength={120}
            autoComplete="off"
            required
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          />
        </label>
        <label className="block font-semibold">
          {de.fieldKind}
          <select
            className={control}
            value={kind}
            onChange={(event) => setKind(event.target.value as Kind)}
          >
            {kinds.map((item) => (
              <option key={item} value={item}>
                {de.fieldKinds[item]}
              </option>
            ))}
          </select>
        </label>
        <label className={check}>
          <input
            type="checkbox"
            checked={required}
            onChange={(event) => setRequired(event.target.checked)}
          />
          {de.fieldRequired}
        </label>
        <label className={check}>
          <input
            type="checkbox"
            checked={personal}
            onChange={(event) => setPersonal(event.target.checked)}
          />
          {de.fieldPersonal}
        </label>
        <label className="block font-semibold">
          {de.fieldVisibility}
          <select
            className={control}
            value={visibility}
            onChange={(event) => setVisibility(event.target.value as View['visibility'])}
          >
            {visibilities.map((item) => (
              <option key={item} value={item}>
                {de.fieldVisibilities[item]}
              </option>
            ))}
          </select>
        </label>
        {kind === 'dropdown' && (
          <label className="block font-semibold">
            {de.fieldChoices}
            <textarea
              className={control}
              rows={4}
              value={choices}
              onChange={(event) => setChoices(event.target.value)}
            />
          </label>
        )}
        {bounded[kind] && (
          <>
            <label className="block font-semibold">
              {limits.minimum}
              <input
                className={control}
                type="number"
                inputMode={kind === 'number' ? 'decimal' : 'numeric'}
                step={kind === 'number' ? 'any' : 1}
                min={kind === 'number' ? undefined : 0}
                max={kind === 'number' ? undefined : 10000}
                value={minimum}
                onChange={(event) => setMinimum(event.target.value)}
              />
            </label>
            <label className="block font-semibold">
              {limits.maximum}
              <input
                className={control}
                type="number"
                inputMode={kind === 'number' ? 'decimal' : 'numeric'}
                step={kind === 'number' ? 'any' : 1}
                min={kind === 'number' ? undefined : 1}
                max={kind === 'number' ? undefined : 10000}
                value={maximum}
                onChange={(event) => setMaximum(event.target.value)}
              />
            </label>
          </>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="submit">{onCancel ? de.fieldSave : de.fieldAdd}</Button>
          {onCancel && (
            <Button variant="outline" onClick={onCancel}>
              {de.fieldCancel}
            </Button>
          )}
        </div>
      </fieldset>
    </form>
  )
}

function Row({ field, scope, id, run }: { field: View; scope: Scope; id: string; run: Run }) {
  const [mode, setMode] = useState<'view' | 'edit' | 'delete'>('view')
  const limits = de.fieldBounds[field.kind === 'number' ? 'number' : 'length']
  const path = { scope, target_id: id, field_id: field.id }
  const meta = [
    de.fieldKinds[field.kind],
    de.fieldVisibilities[field.visibility],
    field.required && de.fieldRequired,
    field.personal && de.fieldPersonal,
    field.minimum !== null && `${limits.minimum}: ${field.minimum}`,
    field.maximum !== null && `${limits.maximum}: ${field.maximum}`,
    field.choices.join(', '),
  ]
    .filter(Boolean)
    .join(' · ')
  return (
    <li data-inherited={field.inherited} className="grid min-w-0 gap-2 border-t border-border pt-3">
      <strong className="break-all">{field.label}</strong>
      <span className="break-words">{meta}</span>
      {field.inherited && <span>{de.fieldInherited}</span>}
      {scope === 'resource' && field.visibility === 'public' && (
        <div className="flex flex-wrap items-center gap-2">
          <span>{field.approved ? de.fieldApproved : de.fieldPending}</span>
          <Button
            variant="outline"
            aria-label={`${field.approved ? de.fieldRevoke : de.fieldApprove}: ${field.label}`}
            onClick={() =>
              run(() =>
                api.PUT(approvalPath, {
                  params: { path: { resource_id: id, field_id: field.id } },
                  body: { version: field.version, approved: !field.approved },
                }),
              )
            }
          >
            {field.approved ? de.fieldRevoke : de.fieldApprove}
          </Button>
        </div>
      )}
      {mode === 'view' && !field.inherited && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            aria-label={`${de.fieldEdit}: ${field.label}`}
            onClick={() => setMode('edit')}
          >
            {de.fieldEdit}
          </Button>
          <Button
            variant="outline"
            aria-label={`${de.fieldDelete}: ${field.label}`}
            onClick={() => setMode('delete')}
          >
            {de.fieldDelete}
          </Button>
        </div>
      )}
      {mode === 'edit' && (
        <FieldForm
          legend={`${de.fieldEdit}: ${field.label}`}
          initial={field}
          onCancel={() => setMode('view')}
          onSubmit={(input) =>
            run(() =>
              api.PUT(itemPath, {
                params: { path },
                body: { ...input, version: field.version },
              }),
            )
          }
        />
      )}
      {mode === 'delete' && (
        <div className="flex flex-wrap gap-2">
          <Button
            aria-label={`${de.fieldDeleteConfirm}: ${field.label}`}
            onClick={() =>
              run(() =>
                api.DELETE(itemPath, {
                  params: { path, query: { version: field.version } },
                }),
              )
            }
          >
            {de.fieldDeleteConfirm}
          </Button>
          <Button variant="outline" onClick={() => setMode('view')}>
            {de.fieldCancel}
          </Button>
        </div>
      )}
    </li>
  )
}

function Control({
  field,
  value,
  error,
  onChange,
}: {
  field: View
  value: string | boolean
  error?: 'required' | 'invalid'
  onChange: (value: string | boolean) => void
}) {
  const note = useId()
  const inputId = useId()
  const shared = {
    id: inputId,
    'aria-describedby': note,
    'aria-invalid': error !== undefined,
    required: field.required,
    autoComplete: 'off',
  }
  const typed = (event: { target: { value: string } }) => onChange(event.target.value)
  let input: ReactElement
  switch (field.kind) {
    case 'text':
      input = <input {...shared} className={control} value={value as string} onChange={typed} />
      break
    case 'number':
      input = (
        <input
          {...shared}
          className={control}
          type="number"
          inputMode="decimal"
          step="any"
          value={value as string}
          onChange={typed}
        />
      )
      break
    case 'multiline':
      input = (
        <textarea
          {...shared}
          className={control}
          rows={4}
          value={value as string}
          onChange={typed}
        />
      )
      break
    case 'dropdown':
      input = (
        <select {...shared} className={control} value={value as string} onChange={typed}>
          <option value="">{de.fieldPreviewChoose}</option>
          {field.choices.map((choice) => (
            <option key={choice} value={choice}>
              {choice}
            </option>
          ))}
        </select>
      )
      break
    case 'checkbox':
      input = (
        <input
          {...shared}
          type="checkbox"
          checked={value as boolean}
          onChange={(event) => onChange(event.target.checked)}
        />
      )
  }
  return (
    <div className="grid gap-1">
      <div
        className={
          field.kind === 'checkbox' ? `${check} flex-row-reverse justify-end` : 'grid gap-1'
        }
      >
        <label htmlFor={inputId} className="font-semibold">
          {field.label}
        </label>
        {input}
      </div>
      <div id={note} className="text-sm">
        {field.required && <p>{de.fieldRequired}</p>}
        {error && (
          <p role="alert" className="text-destructive">
            {de.fieldPreviewErrors[error]}
          </p>
        )}
      </div>
    </div>
  )
}

function Preview({
  id,
  fields,
  stale,
  setStale,
}: {
  id: string
  fields: View[]
  stale: boolean
  setStale: (stale: boolean) => void
}) {
  const client = useQueryClient()
  const [manager, setManager] = useState(false)
  const [values, setValues] = useState<Values>(() =>
    Object.fromEntries(fields.map((field) => [field.id, field.kind === 'checkbox' ? false : ''])),
  )
  const preview = useMutation({
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    mutationFn: async (body: {
      manager: boolean
      values: Record<string, string | number | boolean>
      versions: Record<string, number>
    }): Promise<Verdict> => {
      const { response, error } = await api.POST(previewPath, {
        params: { path: { resource_id: id } },
        body,
      })
      if (response.ok) return { status: 'ok' }
      if (response.status === 409) return { status: 'stale' }
      const parsed = invalid.safeParse(error)
      if (response.status === 422 && parsed.success)
        return { status: 'invalid', errors: parsed.data.detail }
      return { status: 'failed' }
    },
    onSuccess: (verdict) => {
      if (verdict.status !== 'stale') return
      setStale(true)
      client.invalidateQueries({ queryKey: ['fields', 'resource', id] })
    },
  })
  const verdict: Verdict | undefined = preview.isError ? { status: 'failed' } : preview.data
  const errors = verdict?.status === 'invalid' ? verdict.errors : {}
  const shown = fields.filter((field) => manager || field.visibility !== 'administrative')
  function edit(fieldId: string, value: string | boolean) {
    preview.reset()
    setValues({ ...values, [fieldId]: value })
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    setStale(false)
    const sent: Record<string, string | number | boolean> = {}
    for (const field of shown) {
      const value = values[field.id]
      if (field.kind === 'checkbox') sent[field.id] = value
      else if ((value as string).trim() !== '')
        sent[field.id] = field.kind === 'number' ? Number(value) : (value as string)
    }
    preview.mutate({
      manager,
      values: sent,
      versions: Object.fromEntries(shown.map((field) => [field.id, field.version])),
    })
  }
  return (
    <form noValidate onSubmit={submit}>
      <fieldset
        disabled={preview.isPending}
        className="grid min-w-0 gap-3 border-t border-border pt-3"
      >
        <legend className="max-w-full font-bold">{de.fieldPreview}</legend>
        <label className="block font-semibold">
          {de.fieldPreviewRole}
          <select
            className={control}
            value={manager ? 'manager' : 'booker'}
            onChange={(event) => {
              preview.reset()
              setStale(false)
              setManager(event.target.value === 'manager')
            }}
          >
            <option value="booker">{de.fieldPreviewRoles.booker}</option>
            <option value="manager">{de.fieldPreviewRoles.manager}</option>
          </select>
        </label>
        {shown.map((field) => (
          <Control
            key={field.id}
            field={field}
            value={values[field.id]}
            error={errors[field.id]}
            onChange={(value) => edit(field.id, value)}
          />
        ))}
        {stale && <p role="alert">{de.fieldPreviewStale}</p>}
        {verdict?.status === 'invalid' && <p role="alert">{de.fieldPreviewInvalid}</p>}
        {verdict?.status === 'failed' && <p role="alert">{de.fieldPreviewFailed}</p>}
        {verdict?.status === 'ok' && <p role="status">{de.fieldPreviewOk}</p>}
        <Button type="submit">{de.fieldPreviewSubmit}</Button>
      </fieldset>
    </form>
  )
}

function Panel({ scope, id }: { scope: Scope; id: string }) {
  const client = useQueryClient()
  const [created, setCreated] = useState(0)
  const [stale, setStale] = useState(false)
  const key = ['fields', scope, id]
  const query = useQuery({
    queryKey: key,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(listPath, {
        params: { path: { scope, target_id: id } },
        signal,
      })
      if (!data) throw new Error(de.fieldsLoadError)
      return data
    },
  })
  const write = useMutation({
    mutationFn: async (call: Call) => outcome((await call()).response),
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSettled: () => client.invalidateQueries({ queryKey: key }),
  })
  const run: Run = (call, done) => {
    setStale(false)
    write.mutate(call, { onSuccess: done })
  }
  if (query.isError)
    return (
      <p role="alert">
        {de.fieldsLoadError} <Button onClick={() => query.refetch()}>{de.check}</Button>
      </p>
    )
  if (query.isPending) return <p role="status">{de.fieldsLoading}</p>
  const fields = query.data
  const failure = write.isError ? 'failed' : write.data
  return (
    <fieldset
      disabled={write.isPending}
      className="grid min-w-0 grid-cols-1 gap-5 border-0 p-0 wrap-anywhere"
    >
      {fields.length === 0 && <p>{de.fieldNone}</p>}
      <ul className="grid gap-3">
        {fields.map((field) => (
          <Row key={`${field.id}:${field.version}`} field={field} scope={scope} id={id} run={run} />
        ))}
      </ul>
      {failure && failure !== 'ok' && (
        <p role="alert" className="text-destructive">
          {de.fieldWriteErrors[failure]}
        </p>
      )}
      {failure === 'ok' && <p role="status">{de.saved}</p>}
      <FieldForm
        key={created}
        legend={de.fieldAdd}
        initial={blank}
        onSubmit={(input) =>
          run(
            () => api.POST(listPath, { params: { path: { scope, target_id: id } }, body: input }),
            (result) => {
              if (result === 'ok') setCreated(created + 1)
            },
          )
        }
      />
      {scope === 'resource' && (
        <Preview
          key={fields.map((field) => `${field.id}:${field.version}`).join()}
          id={id}
          fields={fields}
          stale={stale}
          setStale={setStale}
        />
      )}
    </fieldset>
  )
}

export function BookingFields({ scope, id }: { scope: Scope; id: string }) {
  const [open, setOpen] = useState(false)
  const panel = useId()
  return (
    <div className="space-y-5">
      <Button aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
        {de.fields}
      </Button>
      <div id={panel}>{open && <Panel scope={scope} id={id} />}</div>
    </div>
  )
}
