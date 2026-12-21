import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useId, useState } from 'react'
import { z } from 'zod'
import { api } from './api'
import { Button } from './components/ui/button'
import { period } from './period'
import type { paths } from './schema'

const de = {
  open: 'Benachrichtigungen',
  title: 'E-Mail-Benachrichtigungen',
  loading: 'Benachrichtigungen werden geladen …',
  loadError: 'Benachrichtigungen nicht verfügbar. Bitte Zugriff und Verbindung prüfen.',
  reload: 'Erneut laden',
  noTransport:
    'Es ist kein E-Mail-Versand eingerichtet. Nachrichten werden derzeit nicht versendet.',
  mandatory:
    'Bestätigungen, Änderungen und Stornierungen an Buchende sowie Sicherheits- und Zugriffshinweise sind Pflichtnachrichten. Sie lassen sich nicht abschalten.',
  extra: 'Zusätzliche Empfänger erhalten dadurch keine Zugriffsrechte.',
  settings: 'Einstellungen',
  organization: 'Standard der Organisation',
  sender: 'Absenderadresse',
  senderDefault: 'Standardabsender',
  senderName: 'Absendername',
  history: 'Zustellverlauf aufbewahren (Tage, 1 bis 1095)',
  historyInvalid: 'Bitte eine ganze Zahl von 1 bis 1095 eingeben.',
  managers: 'Ressourcenverantwortliche benachrichtigen',
  addresses: 'Zusätzliche Empfänger (eine Adresse pro Zeile, höchstens 20)',
  tooMany: 'Höchstens 20 Adressen sind möglich.',
  override: 'Eigene Empfänger für diese Ressource festlegen',
  inherited: 'Ohne eigene Empfänger gilt der Standard der Organisation.',
  save: 'Speichern',
  saved: 'Gespeichert.',
  writeError: 'Speichern fehlgeschlagen. Bitte Zugriff und Verbindung prüfen.',
  changed: 'Inzwischen geändert. Bitte die aktuellen Werte prüfen.',
  invalidSender: 'Diese Absenderadresse ist nicht erlaubt.',
  invalidAddresses: 'Mindestens eine Empfängeradresse ist ungültig.',
  invalid: 'Ungültige Eingabe.',
  deliveries: 'Zustellungen',
  limit: 'Es werden höchstens die 200 neuesten Zustellungen berücksichtigt.',
  none: 'Keine Zustellungen vorhanden.',
  status: 'Status',
  recipient: 'Empfänger',
  attempts: 'Versuche',
  updated: 'Stand',
  resend: 'Erneut senden',
  queued: 'Erneuter Versand vorgemerkt.',
  resendError: 'Erneuter Versand nicht möglich. Bitte Zugriff und Verbindung prüfen.',
  events: {
    created: 'Buchung bestätigt',
    updated: 'Buchung geändert',
    cancelled: 'Buchung storniert',
    access: 'Buchungszugriff entfallen',
    suspend: 'Konto gesperrt',
    reactivate: 'Konto reaktiviert',
    erasure: 'Zeiten nach Datenlöschung freigegeben',
  },
  roles: {
    owner: 'Buchende Person',
    manager: 'Ressourcenverantwortliche',
    extra: 'Zusätzlicher Empfänger',
    user: 'Betroffenes Konto',
    admin: 'Administration',
  },
  statuses: {
    pending: 'Ausstehend',
    sending: 'Wird gesendet',
    sent: 'Versendet',
    failed: 'Fehlgeschlagen',
    suppressed: 'Unterdrückt',
  },
  errors: {
    connection: 'Mailserver nicht erreichbar',
    transient: 'Vorübergehender Fehler',
    rejected: 'Vom Mailserver abgelehnt',
    unverified: 'Keine bestätigte Adresse',
    denied: 'Kein Zugriff mehr',
    superseded: 'Durch eine neuere Nachricht ersetzt',
    removed: 'Empfänger oder Daten entfernt',
    resolved: 'Anlass erledigt',
    restored: 'Nach Wiederherstellung einer Sicherung zurückgehalten',
  },
}

const settingsPath = '/api/v1/notifications/settings'
const resourcePath = '/api/v1/notifications/resources/{resource_id}/settings'
const deliveriesPath = '/api/v1/notifications/deliveries'
const retryPath = '/api/v1/notifications/deliveries/{delivery_id}/retry'

type Settings = paths[typeof settingsPath]['get']['responses'][200]['content']['application/json']
type Organization = NonNullable<Settings['organization']>
type Resource = Settings['resources'][number]
type Delivery =
  paths[typeof deliveriesPath]['get']['responses'][200]['content']['application/json'][number]
type Send = () => Promise<{ response: Response; error?: unknown }>

const field = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const check = 'flex min-h-12 items-center gap-3 font-semibold'
const group = 'grid min-w-0 gap-3 border-t border-border pt-3'
const maxAddresses = 20
const invalid = z.object({
  detail: z.object({ sender: z.string().optional(), addresses: z.string().optional() }),
})
const stamp = new Intl.DateTimeFormat('de-DE', { dateStyle: 'medium', timeStyle: 'short' })

class Rejection extends Error {}

function reason(status: number, error: unknown) {
  if (status === 409) return de.changed
  if (status !== 422) return
  const detail = invalid.safeParse(error).data?.detail
  if (detail?.sender) return de.invalidSender
  if (detail?.addresses) return de.invalidAddresses
  return de.invalid
}

function useWrite() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (send: Send) => {
      const { response, error } = await send()
      if (!response.ok) throw new Rejection(reason(response.status, error))
    },
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSettled: () => client.invalidateQueries({ queryKey: ['session'] }),
  })
}

type Write = { error: Error | null; isSuccess: boolean; isPending: boolean; reset: () => void }

function Feedback({ write, done, failed }: { write: Write; done: string; failed: string }) {
  if (write.error)
    return (
      <p role="alert" className="text-destructive">
        {(write.error instanceof Rejection && write.error.message) || failed}
      </p>
    )
  return write.isSuccess && <p role="status">{done}</p>
}

const split = (value: string) =>
  value
    .split(/[,;\n]/)
    .map((address) => address.trim())
    .filter(Boolean)

function Recipients({
  value,
  problem,
}: {
  value: { managers: boolean; addresses: string[] }
  problem?: string
}) {
  const id = useId()
  return (
    <>
      <label className={check}>
        <input
          type="checkbox"
          name="managers"
          className="size-6 shrink-0"
          defaultChecked={value.managers}
        />
        {de.managers}
      </label>
      <label className="block font-semibold">
        {de.addresses}
        <textarea
          name="addresses"
          className={field}
          rows={3}
          autoComplete="off"
          inputMode="email"
          defaultValue={value.addresses.join('\n')}
          aria-invalid={problem !== undefined}
          aria-describedby={`${id}-hint ${id}-problem`}
        />
      </label>
      <p id={`${id}-hint`} className="text-sm">
        {de.extra}
      </p>
      <p id={`${id}-problem`} className="text-destructive">
        {problem}
      </p>
    </>
  )
}

// The submit button stays outside the version-keyed inputs so that keyboard focus survives a save.
function SettingsForm({
  legend,
  version,
  write,
  onSubmit,
  children,
}: {
  legend: string
  version: number
  write: Write
  onSubmit: (data: FormData) => void
  children: React.ReactNode
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!write.isPending) onSubmit(new FormData(event.currentTarget))
  }
  return (
    <form noValidate onSubmit={submit} onChange={() => !write.isPending && write.reset()}>
      <fieldset className={group}>
        <legend className="max-w-full break-all font-bold">{legend}</legend>
        <div key={version} className="grid min-w-0 gap-3">
          {children}
        </div>
        <Button type="submit" aria-disabled={write.isPending}>
          {de.save}
        </Button>
        <Feedback write={write} done={de.saved} failed={de.writeError} />
      </fieldset>
    </form>
  )
}

function OrganizationSettings({ value, senders }: { value: Organization; senders: string[] }) {
  const write = useWrite()
  const historyId = useId()
  const [problems, setProblems] = useState<{ addresses?: string; history?: string }>({})
  function save(data: FormData) {
    const addresses = split(data.get('addresses') as string)
    const history = Number(data.get('history_days'))
    const found = {
      addresses: addresses.length > maxAddresses ? de.tooMany : undefined,
      history:
        Number.isInteger(history) && history >= 1 && history <= 1095
          ? undefined
          : de.historyInvalid,
    }
    setProblems(found)
    if (found.addresses || found.history) return
    write.mutate(() =>
      api.PUT(settingsPath, {
        body: {
          version: value.version,
          sender: (data.get('sender') as string) || null,
          sender_name: (data.get('sender_name') as string).trim(),
          managers: data.has('managers'),
          addresses,
          history_days: history,
        },
      }),
    )
  }
  return (
    <SettingsForm legend={de.organization} version={value.version} write={write} onSubmit={save}>
      <label className="block font-semibold">
        {de.sender}
        <select
          name="sender"
          className={field}
          // A sender the operator no longer permits falls back to the default.
          defaultValue={senders.find((sender) => sender === value.sender) ?? ''}
        >
          <option value="">{de.senderDefault}</option>
          {senders.map((sender) => (
            <option key={sender} value={sender}>
              {sender}
            </option>
          ))}
        </select>
      </label>
      <label className="block font-semibold">
        {de.senderName}
        <input
          name="sender_name"
          className={field}
          maxLength={120}
          defaultValue={value.sender_name}
        />
      </label>
      <Recipients value={value} problem={problems.addresses} />
      <label className="block font-semibold">
        {de.history}
        <input
          name="history_days"
          className={field}
          inputMode="numeric"
          autoComplete="off"
          defaultValue={value.history_days}
          aria-invalid={problems.history !== undefined}
          aria-describedby={historyId}
        />
      </label>
      <p id={historyId} className="text-destructive">
        {problems.history}
      </p>
    </SettingsForm>
  )
}

function Override({ value, problem }: { value: Resource['override']; problem?: string }) {
  const [own, setOwn] = useState(value !== null)
  return (
    <>
      <label className={check}>
        <input
          type="checkbox"
          name="override"
          className="size-6 shrink-0"
          checked={own}
          onChange={(event) => setOwn(event.target.checked)}
        />
        {de.override}
      </label>
      {own ? (
        <Recipients value={value ?? { managers: true, addresses: [] }} problem={problem} />
      ) : (
        <p>{de.inherited}</p>
      )}
    </>
  )
}

function ResourceSettings({ resource }: { resource: Resource }) {
  const write = useWrite()
  const [problem, setProblem] = useState<string>()
  function save(data: FormData) {
    const own = data.has('override')
    const addresses = own ? split(data.get('addresses') as string) : []
    const excess = addresses.length > maxAddresses
    setProblem(excess ? de.tooMany : undefined)
    if (excess) return
    write.mutate(() =>
      api.PUT(resourcePath, {
        params: { path: { resource_id: resource.id } },
        body: {
          version: resource.version,
          override: own ? { managers: data.has('managers'), addresses } : null,
        },
      }),
    )
  }
  return (
    <SettingsForm legend={resource.name} version={resource.version} write={write} onSubmit={save}>
      <Override value={resource.override} problem={problem} />
    </SettingsForm>
  )
}

function Row({ delivery }: { delivery: Delivery }) {
  const write = useWrite()
  const title = useId()
  const { event, role, status, resource, start_utc, end_utc, timezone, recipient, error } = delivery
  const updated = delivery.updated * 1000
  return (
    <li aria-labelledby={title} className="grid min-w-0 gap-1 border-t border-border pt-3">
      <h4 id={title} className="font-semibold">
        {de.events[event]} · {de.roles[role]}
      </h4>
      <p>
        {de.status}: {de.statuses[status]}
      </p>
      {resource !== null && <p>{resource}</p>}
      {start_utc !== null && end_utc !== null && timezone !== null && (
        <p>{period({ kind: 'timed', start_utc, end_utc, timezone })}</p>
      )}
      {recipient !== null && (
        <p>
          {de.recipient}: {recipient}
        </p>
      )}
      <p>
        {de.attempts}: {delivery.attempts} · {de.updated}:{' '}
        <time dateTime={new Date(updated).toISOString()}>{stamp.format(updated)}</time>
      </p>
      {error !== null && <p>{de.errors[error]}</p>}
      {(status === 'failed' || status === 'suppressed') && (
        <Button
          variant="outline"
          className="justify-self-start"
          aria-describedby={title}
          aria-disabled={write.isPending}
          onClick={() => {
            if (write.isPending) return
            write.mutate(() =>
              api.POST(retryPath, { params: { path: { delivery_id: delivery.id } } }),
            )
          }}
        >
          {de.resend}
        </Button>
      )}
      <Feedback write={write} done={de.queued} failed={de.resendError} />
    </li>
  )
}

const read = (signal: AbortSignal) => ({
  signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
  cache: 'no-store' as const,
})

const fresh = {
  gcTime: 0,
  retry: false,
  networkMode: 'always',
  refetchInterval: 30000,
} as const

function Panel({ id }: { id?: string }) {
  const settings = useQuery({
    ...fresh,
    queryKey: ['session', 'notifications', 'settings'],
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(settingsPath, read(signal))
      if (!data) throw new Error(de.loadError)
      return data
    },
  })
  const deliveries = useQuery({
    ...fresh,
    queryKey: ['session', 'notifications', 'deliveries'],
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(deliveriesPath, read(signal))
      if (!data) throw new Error(de.loadError)
      return data
    },
  })
  const heading = useId()
  // Nothing stays on screen once access can no longer be confirmed.
  if (settings.isError || deliveries.isError)
    return (
      <p role="alert">
        {de.loadError}{' '}
        <Button
          onClick={() => {
            settings.refetch()
            deliveries.refetch()
          }}
        >
          {de.reload}
        </Button>
      </p>
    )
  if (!settings.data || !deliveries.data) return <p role="status">{de.loading}</p>
  const { admin, transport, senders, organization, resources } = settings.data
  // A resource page never offers organization settings, not even to an administrator.
  const shown = id === undefined ? resources : resources.filter((item) => item.id === id)
  const rows =
    id === undefined ? deliveries.data : deliveries.data.filter((item) => item.resource_id === id)
  return (
    <div className="grid min-w-0 grid-cols-1 gap-5 wrap-anywhere">
      {!transport && (
        <p role="alert" className="text-destructive">
          {de.noTransport}
        </p>
      )}
      <p>{de.mandatory}</p>
      <h3 className="font-bold">{de.settings}</h3>
      {id === undefined && admin && organization !== null && (
        <OrganizationSettings value={organization} senders={senders} />
      )}
      {shown.map((resource) => (
        <ResourceSettings key={resource.id} resource={resource} />
      ))}
      <h3 id={heading} className="font-bold">
        {de.deliveries}
      </h3>
      <p className="text-sm">{de.limit}</p>
      {rows.length === 0 ? (
        <p>{de.none}</p>
      ) : (
        <ul aria-labelledby={heading} className="grid min-w-0 gap-3">
          {rows.map((delivery) => (
            <Row key={delivery.id} delivery={delivery} />
          ))}
        </ul>
      )}
    </div>
  )
}

export function Notifications({ id }: { id?: string }) {
  const [open, setOpen] = useState(false)
  const panel = useId()
  return (
    <section aria-label={de.title} className="grid min-w-0 gap-4">
      <Button aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
        {de.open}
      </Button>
      <div id={panel}>{open && <Panel key={id} id={id} />}</div>
    </section>
  )
}
