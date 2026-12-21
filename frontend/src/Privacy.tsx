import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { z } from 'zod'
import { api } from './api'
import { Button } from './components/ui/button'
import type { components } from './schema'

type Policy = components['schemas']['RetentionPolicy']
type Retention = components['schemas']['RetentionView']
type Preview = components['schemas']['ErasurePreview']
type Contact = components['schemas']['ContactReview']
type Confirmation = components['schemas']['ErasureConfirmation']

const retentionPath = '/api/v1/privacy/retention'
const erasurePath = '/api/v1/privacy/erasure/{user_id}'
const retentionKey = ['session', 'privacy', 'retention']
const erasureKey = ['session', 'privacy', 'erasure']

const text = {
  title: 'Datenschutz',
  loading: 'Wird geladen …',
  retry: 'Erneut laden',
  failed: 'Die Anfrage ist fehlgeschlagen.',
  invalid: 'Die Eingaben sind ungültig.',
  errors: {
    expired: 'Die Sitzung ist abgelaufen. Bitte melden Sie sich erneut an.',
    denied: 'Kein Zugriff. Nur Organisationsadministratoren dürfen den Datenschutz verwalten.',
    missing: 'Dieses Konto ist nicht mehr vorhanden.',
    changed: 'Die Daten wurden zwischenzeitlich geändert. Bitte erneut prüfen.',
    last_admin:
      'Der letzte Administrator kann nicht gelöscht werden. Geben Sie zuerst einem anderen Konto Administratorrechte.',
    proof:
      'Eine frische Anmeldung ist erforderlich. Melden Sie sich erneut an und bestätigen Sie die Löschung dann nochmals.',
  },
  retention: 'Aufbewahrungsfristen',
  retentionHint:
    'Nach Ablauf einer Frist werden personenbezogene Angaben automatisch und unwiderruflich entfernt. Statistiken ohne Personenbezug bleiben erhalten.',
  notificationDays: (days: number) =>
    `Benachrichtigungsverlauf: ${days} Tage. Änderbar in den Benachrichtigungseinstellungen.`,
  save: 'Fristen speichern',
  saved: 'Fristen gespeichert.',
  shorten:
    'Sie verkürzen mindestens eine Frist. Ältere personenbezogene Daten werden unwiderruflich entfernt. Fortfahren?',
  erasure: 'Löschung personenbezogener Daten',
  account: 'Konto',
  choose: 'Bitte wählen',
  invited: 'Einladung offen',
  admin: 'Administrator',
  pending: 'Offene Einladung, noch nie angemeldet.',
  affected: 'Betroffene Daten',
  bookings: 'Buchungen zu anonymisieren',
  invitations: 'Einladungen',
  grants: 'Berechtigungen und Mitgliedschaften',
  notifications: 'Benachrichtigungen',
  recipients: 'Zusätzliche E-Mail-Empfänger',
  slots: 'Künftige Buchungen, die storniert werden',
  noSlots: 'Keine künftigen Buchungen.',
  consequences: 'Folgen der Löschung',
  effects: [
    'Die Löschung ist endgültig und kann nicht rückgängig gemacht werden.',
    'Künftige Buchungen werden storniert und die Zeiten freigegeben.',
    'Verbleibende Buchungen und Protokolle werden anonymisiert.',
    'Zugriffsrechte, Sitzungen und Einladungen werden widerrufen.',
    'Die Person erhält keine Stornierungsmail. Zuständige Administratoren erfahren nur die freien Zeiten.',
    'Das Konto beim Identitätsanbieter wird nicht gelöscht.',
    'Sicherungen werden nicht sofort bereinigt, sondern laufen nach ihrer Aufbewahrungszeit aus.',
    'Wenn Sie Ihr eigenes Konto löschen, werden Sie abgemeldet.',
  ],
  contacts: 'Veröffentlichte Kontaktangaben prüfen',
  contactsHint:
    'Prüfen Sie jeden Eintrag auf Angaben zu dieser Person. Markierte Einträge werden entfernt. Treffer auf Name oder E-Mail-Adresse sind vorausgewählt.',
  noContacts: 'Keine veröffentlichten Angaben vorhanden.',
  remove: 'Eintrag entfernen',
  matched: 'Treffer',
  kinds: {
    description: 'Beschreibung',
    location: 'Ort',
    instructions: 'Hinweise',
    contact: 'Kontakt',
    link: 'Link',
  },
  reauthHint:
    'Die Löschung verlangt eine frische Anmeldung. Danach wählen Sie das Konto erneut aus.',
  reauth: 'Erneut anmelden',
  confirm: 'Löschung bestätigen',
  identity: 'Ich habe die Identität der anfragenden Person verifiziert.',
  reviewed: 'Ich habe alle Kontaktangaben geprüft.',
  word: 'LÖSCHEN',
  typed: 'Zur Bestätigung LÖSCHEN eingeben',
  erase: 'Daten endgültig löschen',
  erased: 'Die personenbezogenen Daten wurden gelöscht.',
}

const clocks = [
  { name: 'booking_years', label: 'Buchungsdaten (Jahre nach Buchungsende)', min: 1, max: 10 },
  { name: 'audit_years', label: 'Sonstiges Protokoll (Jahre nach Ereignis)', min: 1, max: 10 },
  { name: 'authentication_days', label: 'Anmeldedaten (Tage)', min: 1, max: 1095 },
  { name: 'invitation_days', label: 'Einladungen (Tage)', min: 1, max: 365 },
  { name: 'marker_days', label: 'Löschvermerke für Sicherungen (Tage)', min: 30, max: 365 },
] as const

const input = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const check = 'flex min-h-12 items-center gap-3'
const box = 'size-5 shrink-0'
const time = new Intl.DateTimeFormat('de-DE', { dateStyle: 'medium', timeStyle: 'short' })
const failure = z.object({
  detail: z.enum(['expired', 'denied', 'missing', 'changed', 'last_admin', 'proof']),
})

class Rejection extends Error {}

function rejection({ response, error }: { response: Response; error?: unknown }) {
  const parsed = failure.safeParse(error)
  if (parsed.success) return new Rejection(text.errors[parsed.data.detail])
  return new Rejection(response.status === 422 ? text.invalid : text.failed)
}

function Failure({ error }: { error: Error }) {
  return (
    <p role="alert" className="text-destructive">
      {error instanceof Rejection ? error.message : text.failed}
    </p>
  )
}

function Unavailable({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <div className="grid gap-2">
      <Failure error={error} />
      <Button variant="outline" onClick={retry}>
        {text.retry}
      </Button>
    </div>
  )
}

function RetentionForm({
  policy,
  busy,
  save,
}: {
  policy: Retention
  busy: boolean
  save: (policy: Policy) => void
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const next: Policy = {
      version: policy.version,
      booking_years: Number(values.get('booking_years')),
      audit_years: Number(values.get('audit_years')),
      authentication_days: Number(values.get('authentication_days')),
      invitation_days: Number(values.get('invitation_days')),
      marker_days: Number(values.get('marker_days')),
    }
    const shortened = clocks.some(({ name }) => next[name] < policy[name])
    if (!shortened || window.confirm(text.shorten)) save(next)
  }
  return (
    <form onSubmit={submit}>
      <fieldset disabled={busy} className="grid min-w-0 gap-3 border-0 p-0">
        {clocks.map(({ name, label, min, max }) => (
          <label key={name} className="font-semibold">
            {label}
            <input
              className={input}
              type="number"
              inputMode="numeric"
              name={name}
              min={min}
              max={max}
              step={1}
              required
              defaultValue={policy[name]}
            />
          </label>
        ))}
        <p className="text-muted text-sm">{text.notificationDays(policy.notification_days)}</p>
        <Button type="submit">{text.save}</Button>
      </fieldset>
    </form>
  )
}

function RetentionSettings() {
  const client = useQueryClient()
  const query = useQuery({
    queryKey: retentionKey,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const result = await api.GET(retentionPath, { signal, cache: 'no-store' })
      if (!result.data) throw rejection(result)
      return result.data
    },
  })
  const write = useMutation({
    mutationFn: async (body: Policy) => {
      const result = await api.PUT(retentionPath, { body })
      if (!result.response.ok) throw rejection(result)
    },
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSettled: () => client.invalidateQueries({ queryKey: retentionKey }),
  })
  return (
    <section className="grid min-w-0 gap-3" aria-labelledby="privacy-retention">
      <h3 id="privacy-retention" className="font-bold text-lg">
        {text.retention}
      </h3>
      <p>{text.retentionHint}</p>
      {query.isPending && <p role="status">{text.loading}</p>}
      {query.isError ? (
        <Unavailable error={query.error} retry={() => query.refetch()} />
      ) : (
        query.data && (
          <RetentionForm
            key={query.data.version}
            policy={query.data}
            busy={write.isPending}
            save={write.mutate}
          />
        )
      )}
      {write.error && <Failure error={write.error} />}
      {write.isSuccess && <p role="status">{text.saved}</p>}
    </section>
  )
}

function Contacts({
  contacts,
  remove,
  toggle,
}: {
  contacts: Contact[]
  remove: Set<string>
  toggle: (key: string) => void
}) {
  // Removal is by content, so identical entries of several resources share one choice.
  const entries = new Map<string, [Contact, ...Contact[]]>()
  for (const contact of contacts) {
    const same = entries.get(contact.key)
    if (same) same.push(contact)
    else entries.set(contact.key, [contact])
  }
  return (
    <fieldset className="grid min-w-0 gap-3 border-0 p-0">
      <legend className="font-bold">{text.contacts}</legend>
      <p>{text.contactsHint}</p>
      {contacts.length === 0 && <p>{text.noContacts}</p>}
      {[...entries].map(([key, places]) => {
        const [{ text: content, url, matched }] = places
        const where = places
          .map(({ resource, kind }) => `${resource} (${text.kinds[kind]})`)
          .join(', ')
        return (
          <div key={key} className="min-w-0 border-t border-border pt-2 break-words">
            <p className="font-semibold">
              {where}
              {matched && ` · ${text.matched}`}
            </p>
            <p className="whitespace-pre-wrap">{content}</p>
            {url && <p className="break-all">{url}</p>}
            <label className={check}>
              <input
                className={box}
                type="checkbox"
                checked={remove.has(key)}
                onChange={() => toggle(key)}
              />
              <span className="min-w-0 break-all">
                {text.remove}: {where} – {content || url}
              </span>
            </label>
          </div>
        )
      })}
    </fieldset>
  )
}

function Review({
  preview,
  busy,
  erase,
}: {
  preview: Preview
  busy: boolean
  erase: (confirmation: Confirmation) => void
}) {
  const [remove, setRemove] = useState(
    () => new Set(preview.contacts.filter(({ matched }) => matched).map(({ key }) => key)),
  )
  const [identified, setIdentified] = useState(false)
  const [reviewed, setReviewed] = useState(false)
  const [typed, setTyped] = useState('')
  const ready = identified && reviewed && typed.trim() === text.word

  function toggle(key: string) {
    const next = new Set(remove)
    if (!next.delete(key)) next.add(key)
    setRemove(next)
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    erase({
      version: preview.version,
      identity_verified: true,
      contacts_reviewed: true,
      remove_contacts: [...remove],
    })
  }
  return (
    <div className="grid min-w-0 gap-5">
      <section className="grid min-w-0 gap-2" aria-labelledby="privacy-affected">
        <h4 id="privacy-affected" className="font-bold">
          {text.affected}: <span className="break-all">{preview.label}</span>
        </h4>
        {preview.pending && <p>{text.pending}</p>}
        <ul className="list-disc pl-5">
          {(['bookings', 'invitations', 'grants', 'notifications', 'recipients'] as const).map(
            (name) => (
              <li key={name}>
                {text[name]}: {preview[name]}
              </li>
            ),
          )}
        </ul>
        <p className="font-semibold">{text.slots}</p>
        {preview.slots.length === 0 ? (
          <p>{text.noSlots}</p>
        ) : (
          <ul className="list-disc pl-5 break-words">
            {preview.slots.map(({ resource, start_utc, end_utc }) => (
              <li key={`${resource}:${start_utc}:${end_utc}`}>
                {resource}: {time.formatRange(start_utc * 1000, end_utc * 1000)}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="grid gap-2" aria-labelledby="privacy-consequences">
        <h4 id="privacy-consequences" className="font-bold">
          {text.consequences}
        </h4>
        <ul className="list-disc pl-5">
          {text.effects.map((effect) => (
            <li key={effect}>{effect}</li>
          ))}
        </ul>
      </section>
      <form method="post" action="/admin/reauthenticate" className="grid gap-2">
        <p>{text.reauthHint}</p>
        <Button type="submit" variant="outline">
          {text.reauth}
        </Button>
      </form>
      <form aria-label={text.confirm} onSubmit={submit}>
        <fieldset disabled={busy} className="grid min-w-0 gap-3 border-0 p-0">
          <Contacts contacts={preview.contacts} remove={remove} toggle={toggle} />
          <label className={check}>
            <input
              className={box}
              type="checkbox"
              checked={identified}
              onChange={(event) => setIdentified(event.target.checked)}
            />
            {text.identity}
          </label>
          <label className={check}>
            <input
              className={box}
              type="checkbox"
              checked={reviewed}
              onChange={(event) => setReviewed(event.target.checked)}
            />
            {text.reviewed}
          </label>
          <label className="font-semibold">
            {text.typed}
            <input
              className={input}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
            />
          </label>
          <Button type="submit" disabled={!ready} className="disabled:opacity-50">
            {text.erase}
          </Button>
        </fieldset>
      </form>
    </div>
  )
}

function Erasure() {
  const client = useQueryClient()
  const [selected, setSelected] = useState('')
  const users = useQuery({
    queryKey: ['session', 'users'],
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/v1/users', { signal, cache: 'no-store' })
      if (!result.data) throw rejection(result)
      return result.data
    },
  })
  const preview = useQuery({
    queryKey: [...erasureKey, selected],
    enabled: selected !== '',
    gcTime: 0,
    retry: false,
    // A refetch resets the review, so only writes may trigger one.
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    queryFn: async ({ signal }) => {
      const params = { path: { user_id: selected } }
      const result = await api.GET(erasurePath, { params, signal, cache: 'no-store' })
      if (!result.data) throw rejection(result)
      return result.data
    },
  })
  const write = useMutation({
    mutationFn: async (body: Confirmation) => {
      const params = { path: { user_id: selected } }
      const result = await api.POST(erasurePath, { params, body })
      if (!result.response.ok) throw rejection(result)
    },
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSuccess: () => {
      // The account is gone; its preview must not be fetched again.
      client.removeQueries({ queryKey: erasureKey })
      setSelected('')
    },
    onSettled: () => client.invalidateQueries({ queryKey: ['session'] }),
  })
  return (
    <section className="grid min-w-0 gap-3" aria-labelledby="privacy-erasure">
      <h3 id="privacy-erasure" className="font-bold text-lg">
        {text.erasure}
      </h3>
      {users.isPending && <p role="status">{text.loading}</p>}
      {users.isError ? (
        <Unavailable error={users.error} retry={() => users.refetch()} />
      ) : (
        users.data && (
          <label className="font-semibold">
            {text.account}
            <select
              className={input}
              value={selected}
              disabled={write.isPending}
              onChange={(event) => {
                write.reset()
                setSelected(event.target.value)
              }}
            >
              <option value="">{text.choose}</option>
              {users.data.map((user) => (
                <option key={user.id} value={user.id}>
                  {[
                    user.name,
                    user.email ?? user.id,
                    user.pending && text.invited,
                    user.admin && text.admin,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </option>
              ))}
            </select>
          </label>
        )
      )}
      {write.error && <Failure error={write.error} />}
      {write.isSuccess && <p role="status">{text.erased}</p>}
      {selected &&
        (preview.isError ? (
          <Unavailable error={preview.error} retry={() => preview.refetch()} />
        ) : preview.data ? (
          <Review
            key={`${selected}:${preview.dataUpdatedAt}`}
            preview={preview.data}
            busy={write.isPending || preview.isFetching}
            erase={write.mutate}
          />
        ) : (
          <p role="status">{text.loading}</p>
        ))}
    </section>
  )
}

export function Privacy() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-5">
      <Button aria-expanded={open} onClick={() => setOpen(!open)}>
        {text.title}
      </Button>
      {open && (
        <div className="grid min-w-0 gap-7">
          <RetentionSettings />
          <Erasure />
        </div>
      )}
    </div>
  )
}
