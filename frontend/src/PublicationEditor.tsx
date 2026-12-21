import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { api } from './api'
import { Button } from './components/ui/button'
import { de } from './de'
import type { components } from './schema'

type Publication = components['schemas']['Publication']
type Entry = Publication['items'][number]
type Draft = Omit<Entry, 'url'> & { key: number; url: string }
type Outcome = 'ok' | 'conflict' | 'invalid' | 'failed'

const path = '/api/v1/resources/{resource_id}/publication'
const control = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const visibilities = Object.keys(de.pubVisibilities) as Publication['visibility'][]
const kinds = Object.keys(de.pubKinds) as Entry['kind'][]
const accesses = Object.keys(de.pubAccesses) as Entry['access'][]
const maxItems = 50

function outcome(response: Response): Outcome {
  if (response.ok) return 'ok'
  if (response.status === 409) return 'conflict'
  if (response.status === 422) return 'invalid'
  return 'failed'
}

function secure(address: string) {
  if (address.length > 2048) return false
  try {
    const url = new URL(address)
    return url.protocol === 'https:' && !url.username && !url.password
  } catch {
    return false
  }
}

// Maps each invalid control id to its message, in document order.
function check(base: string, hours: string, items: Draft[]) {
  const problems = new Map<string, string>()
  const count = /^\d+$/.test(hours.trim()) ? Number(hours) : Number.NaN
  if (!(count <= 8760)) problems.set(`${base}-hours`, de.pubProblems.hours)
  for (const item of items) {
    const text = item.text.trim()
    if (text.length < 1 || text.length > 2000)
      problems.set(`${base}-${item.key}-text`, de.pubProblems.text)
    if (item.kind === 'link' && !secure(item.url.trim()))
      problems.set(`${base}-${item.key}-url`, de.pubProblems.url)
  }
  return problems
}

function Row({
  base,
  index,
  item,
  problems,
  patch,
  remove,
}: {
  base: string
  index: number
  item: Draft
  problems: Map<string, string> | null
  patch: (part: Partial<Draft>) => void
  remove: () => void
}) {
  const name = `${de.pubItem} ${index + 1}`
  const textId = `${base}-${item.key}-text`
  const urlId = `${base}-${item.key}-url`
  const textProblem = problems?.get(textId)
  const urlProblem = problems?.get(urlId)
  return (
    <fieldset className="grid min-w-0 gap-3 border-t border-border pt-3">
      <legend className="font-bold">{name}</legend>
      <label className="block font-semibold">
        {de.pubKind}
        <select
          className={control}
          value={item.kind}
          onChange={(event) => patch({ kind: event.target.value as Draft['kind'] })}
        >
          {kinds.map((kind) => (
            <option key={kind} value={kind}>
              {de.pubKinds[kind]}
            </option>
          ))}
        </select>
      </label>
      <label className="block font-semibold">
        {de.pubAccess}
        <select
          className={control}
          value={item.access}
          onChange={(event) => patch({ access: event.target.value as Draft['access'] })}
        >
          {accesses.map((access) => (
            <option key={access} value={access}>
              {de.pubAccesses[access]}
            </option>
          ))}
        </select>
      </label>
      <label className="block font-semibold">
        {de.pubText}
        <textarea
          id={textId}
          className={control}
          rows={3}
          value={item.text}
          aria-invalid={textProblem !== undefined}
          aria-describedby={`${textId}-problem`}
          onChange={(event) => patch({ text: event.target.value })}
        />
      </label>
      <p id={`${textId}-problem`} className="text-destructive">
        {textProblem}
      </p>
      {item.kind === 'link' && (
        <>
          <label className="block font-semibold">
            {de.pubUrl}
            <input
              id={urlId}
              type="url"
              inputMode="url"
              autoComplete="off"
              className={control}
              value={item.url}
              aria-invalid={urlProblem !== undefined}
              aria-describedby={`${urlId}-problem`}
              onChange={(event) => patch({ url: event.target.value })}
            />
          </label>
          <p id={`${urlId}-problem`} className="text-destructive">
            {urlProblem}
          </p>
        </>
      )}
      <Button variant="outline" aria-label={`${de.pubRemove}: ${name}`} onClick={remove}>
        {de.pubRemove}
      </Button>
    </fieldset>
  )
}

function Editor({
  data,
  onEdit,
  onSave,
}: {
  data: Publication
  onEdit: () => void
  onSave: (body: Publication) => void
}) {
  const base = useId()
  const next = useRef(data.items.length)
  const focus = useRef<string | null>(null)
  const [visibility, setVisibility] = useState(data.visibility)
  const [hours, setHours] = useState(String(data.owner_hours))
  const [items, setItems] = useState<Draft[]>(() =>
    data.items.map((item, key) => ({ ...item, key, url: item.url ?? '' })),
  )
  const [shown, setShown] = useState(false)
  const problems = check(base, hours, items)
  const hoursProblem = shown ? problems.get(`${base}-hours`) : undefined
  // Focus targets exist only after the render that adds or removes them.
  useEffect(() => {
    if (!focus.current) return
    ;(document.getElementById(focus.current) as HTMLElement).focus()
    focus.current = null
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    const [first] = problems.keys()
    if (first !== undefined) {
      setShown(true)
      ;(document.getElementById(first) as HTMLElement).focus()
      return
    }
    onSave({
      version: data.version,
      visibility,
      owner_hours: Number(hours),
      items: items.map(({ kind, access, text, url }) => ({
        kind,
        access,
        text: text.trim(),
        url: kind === 'link' ? url.trim() : null,
      })),
    })
  }

  return (
    <form noValidate className="grid min-w-0 grid-cols-1 gap-5 wrap-anywhere" onSubmit={submit}>
      <p>{de.pubExplain}</p>
      <fieldset className="grid min-w-0 gap-2 border-0 p-0">
        <legend className="font-bold">{de.pubVisibility}</legend>
        {visibilities.map((value) => (
          <label key={value} className="flex min-h-12 items-start gap-3">
            <input
              type="radio"
              name={`${base}-visibility`}
              className="mt-3 size-6 shrink-0"
              checked={visibility === value}
              aria-labelledby={`${base}-${value}-label`}
              aria-describedby={`${base}-${value}-hint`}
              onChange={() => {
                onEdit()
                setVisibility(value)
              }}
            />
            <span className="min-w-0">
              <span id={`${base}-${value}-label`} className="block font-semibold">
                {de.pubVisibilities[value]}
              </span>
              <span id={`${base}-${value}-hint`} className="block">
                {de.pubVisibilityHints[value]}
              </span>
            </span>
          </label>
        ))}
      </fieldset>
      <div className="grid gap-2">
        <label className="block font-semibold">
          {de.pubHours}
          <input
            id={`${base}-hours`}
            inputMode="numeric"
            autoComplete="off"
            className={control}
            value={hours}
            aria-invalid={hoursProblem !== undefined}
            aria-describedby={`${base}-hours-hint ${base}-hours-problem`}
            onChange={(event) => {
              onEdit()
              setHours(event.target.value)
            }}
          />
        </label>
        <p id={`${base}-hours-hint`}>{de.pubHoursHint}</p>
        <p id={`${base}-hours-problem`} className="text-destructive">
          {hoursProblem}
        </p>
      </div>
      <h3 id={`${base}-items`} tabIndex={-1} className="font-bold">
        {de.pubItems}
      </h3>
      <p>{de.pubItemsHint}</p>
      {items.length === 0 && <p>{de.pubNoItems}</p>}
      {items.map((item, index) => (
        <Row
          key={item.key}
          base={base}
          index={index}
          item={item}
          problems={shown ? problems : null}
          patch={(part) => {
            onEdit()
            setItems(items.map((other) => (other === item ? { ...item, ...part } : other)))
          }}
          remove={() => {
            if (!window.confirm(`${de.pubItem} ${index + 1}: ${de.pubRemoveConfirm}`)) return
            onEdit()
            focus.current = `${base}-items`
            setItems(items.filter((other) => other !== item))
          }}
        />
      ))}
      <Button
        variant="outline"
        disabled={items.length >= maxItems}
        onClick={() => {
          onEdit()
          const key = next.current++
          focus.current = `${base}-${key}-text`
          setItems([...items, { key, kind: 'description', access: 'owner', text: '', url: '' }])
        }}
      >
        {de.pubAdd}
      </Button>
      {shown && problems.size > 0 && (
        <p role="alert" className="text-destructive">
          {de.pubFix}
        </p>
      )}
      <Button type="submit">{de.pubSave}</Button>
    </form>
  )
}

function Panel({ id }: { id: string }) {
  const client = useQueryClient()
  const key = ['session', 'publication', id]
  const query = useQuery({
    queryKey: key,
    gcTime: 0,
    retry: false,
    // A refetch on focus would replace the version and discard unsaved input.
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(path, { params: { path: { resource_id: id } }, signal })
      if (!data) throw new Error(de.pubLoadError)
      return data
    },
  })
  const write = useMutation({
    mutationFn: async (body: Publication) =>
      outcome((await api.PUT(path, { params: { path: { resource_id: id } }, body })).response),
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSuccess: (result) => {
      if (result === 'ok') client.invalidateQueries({ queryKey: ['discovery'] })
    },
    onSettled: () => client.invalidateQueries({ queryKey: key }),
  })
  if (query.isError)
    return (
      <p role="alert">
        {de.pubLoadError} <Button onClick={() => query.refetch()}>{de.check}</Button>
      </p>
    )
  if (query.isPending) return <p role="status">{de.pubLoading}</p>
  const failure = write.isError ? 'failed' : write.data
  return (
    <fieldset disabled={write.isPending} className="grid min-w-0 gap-5 border-0 p-0">
      {failure && failure !== 'ok' && (
        <p role="alert" className="text-destructive">
          {de.pubWriteErrors[failure]}
        </p>
      )}
      {failure === 'ok' && <p role="status">{de.saved}</p>}
      <Editor
        key={query.data.version}
        data={query.data}
        onEdit={write.reset}
        onSave={write.mutate}
      />
    </fieldset>
  )
}

export function PublicationEditor({ id }: { id: string }) {
  const [open, setOpen] = useState(false)
  const panel = useId()
  return (
    <div className="space-y-5">
      <Button aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
        {de.pubTitle}
      </Button>
      <div id={panel}>{open && <Panel id={id} />}</div>
    </div>
  )
}
