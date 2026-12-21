import { useQuery } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { api } from './api'
import { Button } from './components/ui/button'
import type { components, paths } from './schema'

type Page = components['schemas']['AuditPage']
type Entry = components['schemas']['AuditEntry']
type Entity = components['schemas']['AuditEntity']
type Filters = Omit<
  NonNullable<paths['/api/v1/audit']['get']['parameters']['query']>,
  'resource_id' | 'offset'
>

const text = {
  title: 'Änderungsprotokoll',
  loading: 'Protokoll wird geladen …',
  failed: 'Das Protokoll ist nicht verfügbar.',
  retry: 'Erneut laden',
  filter: 'Protokoll filtern',
  apply: 'Filtern',
  reset: 'Filter zurücksetzen',
  category: 'Bereich',
  action: 'Aktion',
  actor: 'Ausgeführt von',
  owner: 'Gebucht für',
  entity: 'Betroffenes Objekt',
  since: 'Von',
  until: 'Bis',
  all: 'Alle',
  unknown: 'Nicht mehr zugeordnet',
  only: 'Nur dieses Objekt',
  list: 'Protokolleinträge',
  empty: 'Keine Einträge.',
  zone: 'Zeitzone',
  newer: 'Neuere Einträge',
  older: 'Ältere Einträge',
}
const categories = {
  configuration: 'Konfiguration',
  permission: 'Berechtigungen',
  booking: 'Buchungen',
  security: 'Sicherheit',
  privacy: 'Datenschutz',
}
const kinds = {
  organization: 'Organisation',
  type: 'Ressourcentyp',
  resource: 'Ressource',
  booking: 'Buchung',
  user: 'Benutzerkonto',
  group: 'Zugriffsgruppe',
  booking_group: 'Buchungsgruppe',
}
const actions: Record<string, string> = {
  configure: 'Organisation geändert',
  'type.create': 'Ressourcentyp angelegt',
  'type.rename': 'Ressourcentyp umbenannt',
  'resource.create': 'Ressource angelegt',
  'resource.rename': 'Ressource umbenannt',
  'resource.delete': 'Ressource gelöscht',
  state: 'Status geändert',
  timezone: 'Zeitzone geändert',
  publication: 'Veröffentlichung geändert',
  'field.save': 'Buchungsfeld gespeichert',
  'field.remove': 'Buchungsfeld entfernt',
  'field.approve': 'Buchungsfeld zur Veröffentlichung freigegeben',
  'field.revoke': 'Freigabe eines Buchungsfelds zurückgenommen',
  'permission.group': 'Zugriffsgruppe angelegt',
  'permission.member': 'Gruppenmitgliedschaft geändert',
  'permission.mapping': 'Anbieterzuordnung geändert',
  'permission.grant': 'Ressourcenrecht geändert',
  'mapped.add': 'Mitgliedschaft über Anbieter hinzugefügt',
  'mapped.remove': 'Mitgliedschaft über Anbieter entfernt',
  'booking_group.configure': 'Buchungsgruppen konfiguriert',
  'booking_group.create': 'Buchungsgruppe angelegt',
  'booking_group.update': 'Buchungsgruppe geändert',
  'booking_group.assign': 'Buchungsgruppen zugewiesen',
  invite: 'Einladung erstellt',
  withdraw: 'Einladung zurückgezogen',
  register: 'Konto registriert',
  claim: 'Einladung angenommen',
  'admin.mapped': 'Administratorrolle erhalten',
  'admin.unmapped': 'Administratorrolle verloren',
  'email.changed': 'E-Mail-Adresse geändert',
  'edit.name': 'Name geändert',
  'edit.note': 'Notiz geändert',
  suspend: 'Konto gesperrt',
  reactivate: 'Konto reaktiviert',
  delete: 'Konto gelöscht',
  'login.admin': 'Anmeldung als Administrator',
  'login.assigned': 'Anmeldung',
  'login.unassigned': 'Anmeldung ohne Ressourcenzugriff',
  'login.suspended': 'Anmeldung eines gesperrten Kontos abgewiesen',
  logout: 'Abmeldung',
  'logout.provider': 'Abmeldung durch den Anbieter',
  reauthenticate: 'Erneute Authentifizierung',
  'reauthenticate.denied': 'Erneute Authentifizierung abgewiesen',
  created: 'Buchung angelegt',
  updated: 'Buchung geändert',
  cancelled: 'Buchung storniert',
  'privacy.erasure': 'Personenbezogene Daten gelöscht',
  'privacy.retention': 'Aufbewahrungsfristen geändert',
  'tsv.init': 'Sportbus eingerichtet',
  'invitation.expired': 'Einladung abgelaufen',
}
const keys: Record<string, string> = {
  name: 'Name',
  role: 'Rolle',
  provider: 'Anbietergruppe',
  enabled: 'Buchungsgruppen aktiviert',
  active: 'Aktiv',
  group: 'Gruppe',
  groups: 'Gruppen',
  default: 'Standardgruppe',
  operation: 'Vorgang',
  template: 'Vorlage',
  type: 'Ressourcentyp',
  change: 'Änderung',
  previous_interval: 'Bisheriger Zeitraum',
  interval: 'Neuer Zeitraum',
  purpose_changed: 'Zweck geändert',
  group_changed: 'Buchungsgruppe geändert',
  owner_changed: 'Gebucht für geändert',
  fields_changed: 'Buchungsfelder geändert',
  reason: 'Begründung',
  field: 'Buchungsfeld',
  version: 'Version',
  owner_hours: 'Stunden vor Buchungsbeginn',
  items: 'Informationen',
}
// Only coded values are translated; a name may happen to read like a code.
const coded: Record<string, Record<string, string>> = {
  operation: { add: 'hinzugefügt', remove: 'entfernt' },
  role: { booker: 'Buchen', manager: 'Verwalten' },
  enabled: { true: 'ja', false: 'nein' },
  active: { true: 'ja', false: 'nein' },
  purpose_changed: { true: 'ja' },
  group_changed: { true: 'ja' },
  owner_changed: { true: 'ja' },
  fields_changed: { true: 'ja' },
}
// The server's page size.
const pageSize = 50
const field = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const label = 'block min-w-0 font-semibold'

const described = ({ kind, label: name }: Entity) =>
  kind === 'organization' ? kinds[kind] : `${kinds[kind]}: ${name}`

function Choices({
  name,
  title,
  value,
  options,
}: {
  name: string
  title: string
  value: string | null | undefined
  options: [string, string][]
}) {
  // A narrowed page may no longer offer the applied value, which must still stay selected.
  const missing = value && !options.some(([key]) => key === value)
  return (
    <label className={label}>
      {title}
      <select name={name} className={field} defaultValue={value ?? ''}>
        <option value="">{text.all}</option>
        {options.map(([key, shown]) => (
          <option key={key} value={key}>
            {shown}
          </option>
        ))}
        {missing && <option value={value}>{value}</option>}
      </select>
    </label>
  )
}

function Filter({
  page,
  filters,
  apply,
}: {
  page: Page
  filters: Filters
  apply: (filters: Filters) => void
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const chosen = [...new FormData(event.currentTarget)].filter(([, value]) => value)
    apply(Object.fromEntries(chosen))
  }
  return (
    <form aria-label={text.filter} className="grid min-w-0 gap-3" onSubmit={submit}>
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <Choices
          name="category"
          title={text.category}
          value={filters.category}
          options={Object.entries(categories)}
        />
        <Choices
          name="action"
          title={text.action}
          value={filters.action}
          options={page.actions.map((key) => [key, actions[key] ?? key])}
        />
        <Choices
          name="actor"
          title={text.actor}
          value={filters.actor}
          options={page.actors.map((actor) => [actor.id, actor.label])}
        />
        <Choices
          name="entity"
          title={text.entity}
          value={filters.entity}
          options={page.entities.map((entity) => [entity.id, described(entity)])}
        />
        <label className={label}>
          {text.since}
          <input type="date" name="since" className={field} defaultValue={filters.since ?? ''} />
        </label>
        <label className={label}>
          {text.until}
          <input type="date" name="until" className={field} defaultValue={filters.until ?? ''} />
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit">{text.apply}</Button>
        <Button variant="outline" onClick={() => apply({})}>
          {text.reset}
        </Button>
      </div>
    </form>
  )
}

function Row({
  entry,
  time,
  only,
}: {
  entry: Entry
  time: Intl.DateTimeFormat
  only: (entity: string) => void
}) {
  const at = entry.occurred * 1000
  const { entity } = entry
  return (
    <li className="grid min-w-0 gap-1 border-t border-border pt-3 wrap-anywhere">
      <h3 className="font-semibold">{actions[entry.action] ?? entry.action}</h3>
      <p>
        <time dateTime={new Date(at).toISOString()}>{time.format(at)}</time> ·{' '}
        {categories[entry.category]}
      </p>
      <p>
        {text.actor}: {entry.actor ?? text.unknown}
      </p>
      {entry.category === 'booking' && (
        <p>
          {text.owner}: {entry.owner ?? text.unknown}
        </p>
      )}
      {entity && <p>{described(entity)}</p>}
      {entry.changes.map(({ key, value }) => (
        <p key={key} className="whitespace-pre-wrap">
          {keys[key] ?? key}: {coded[key]?.[value] ?? value}
        </p>
      ))}
      {entity && entity.kind !== 'organization' && (
        <Button variant="outline" className="justify-self-start" onClick={() => only(entity.id)}>
          {text.only}
        </Button>
      )}
    </li>
  )
}

function Log({ id }: { id?: string }) {
  const [filters, setFilters] = useState<Filters>({})
  const [offset, setOffset] = useState(0)
  const query = useQuery({
    queryKey: ['session', 'audit', id, filters, offset],
    gcTime: 0,
    retry: false,
    networkMode: 'always',
    refetchInterval: 30000,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET('/api/v1/audit', {
        params: { query: { ...filters, resource_id: id, offset } },
        signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
      })
      if (!data) throw new Error(text.failed)
      return data
    },
  })
  function apply(next: Filters) {
    setFilters(next)
    setOffset(0)
  }
  // Nothing stays on screen once access can no longer be confirmed.
  if (query.isError)
    return (
      <p role="alert">
        {text.failed} <Button onClick={() => query.refetch()}>{text.retry}</Button>
      </p>
    )
  const page = query.data
  if (!page) return <p role="status">{text.loading}</p>
  const time = new Intl.DateTimeFormat('de-DE', {
    timeZone: page.timezone,
    dateStyle: 'medium',
    timeStyle: 'medium',
  })
  return (
    <div className="grid min-w-0 gap-4">
      <Filter key={JSON.stringify(filters)} page={page} filters={filters} apply={apply} />
      <p>
        {text.zone}: {page.timezone}
      </p>
      {page.entries.length === 0 ? (
        <p>{text.empty}</p>
      ) : (
        <ol aria-label={text.list} className="grid min-w-0 gap-3">
          {page.entries.map((entry, index) => (
            <Row
              // biome-ignore lint/suspicious/noArrayIndexKey: Read-only rows; IDs would leak counts.
              key={index}
              entry={entry}
              time={time}
              only={(entity) => apply({ ...filters, entity })}
            />
          ))}
        </ol>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="outline"
          disabled={offset === 0}
          onClick={() => setOffset(offset - pageSize)}
        >
          {text.newer}
        </Button>
        <Button
          variant="outline"
          disabled={!page.more}
          onClick={() => setOffset(offset + pageSize)}
        >
          {text.older}
        </Button>
      </div>
    </div>
  )
}

export function Audit({ id }: { id?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <section aria-label={text.title} className="grid min-w-0 gap-4">
      <Button aria-expanded={open} onClick={() => setOpen(!open)}>
        {text.title}
      </Button>
      {open && <Log key={id} id={id} />}
    </section>
  )
}
