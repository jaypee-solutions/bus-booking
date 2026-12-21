import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { z } from 'zod'
import { api } from './api'
import { Button } from './components/ui/button'
import { de } from './de'
import type { components, paths } from './schema'

type View = components['schemas']['BookingGroupsView']
type Group = View['groups'][number]
type Change = NonNullable<
  paths['/api/v1/booking-groups']['post']['requestBody']
>['content']['application/json']
type Send = (body: Change, onSuccess?: () => void) => void

const path = '/api/v1/booking-groups'
const field = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const conflict = z.object({ detail: z.enum(['changed', 'duplicate']) })

class Rejection extends Error {}

function useChange() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (body: Change) => {
      const { response, error } = await api.POST(path, { body })
      if (response.ok) return
      const parsed = conflict.safeParse(error)
      if (response.status === 409 && parsed.success)
        throw new Rejection(de.bgErrors[parsed.data.detail])
      if (response.status === 422) throw new Rejection(de.bgErrors.invalid)
      throw new Rejection(de.bgErrors.failed)
    },
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSettled: () => client.invalidateQueries({ queryKey: ['session', 'booking-groups'] }),
  })
}

function submit(action: () => void) {
  return (event: FormEvent) => {
    event.preventDefault()
    action()
  }
}

function NameForm({
  label,
  action,
  initial,
  send,
}: {
  label: string
  action: string
  initial: string
  send: (name: string, onSuccess: () => void) => void
}) {
  const [name, setName] = useState(initial)
  const clean = name.trim()
  return (
    <form className="grid gap-2" onSubmit={submit(() => send(clean, () => setName('')))}>
      <label className="block font-semibold">
        {label}
        <input
          className={field}
          maxLength={120}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <Button type="submit" disabled={!clean || clean === initial}>
        {action}
      </Button>
    </form>
  )
}

function GroupRow({ view, group, send }: { view: View; group: Group; send: Send }) {
  return (
    <fieldset className="grid min-w-0 gap-3 border-t border-border pt-3">
      <legend className="max-w-full break-all font-bold">{group.name}</legend>
      <p>{group.active ? de.states.active : de.states.inactive}</p>
      <NameForm
        label={`${de.bgGroupName}: ${group.name}`}
        action={`${de.bgRename}: ${group.name}`}
        initial={group.name}
        send={(name) =>
          send({
            version: view.version,
            kind: 'update',
            group_id: group.id,
            name,
            active: group.active,
          })
        }
      />
      <Button
        variant="outline"
        aria-label={`${group.active ? de.bgDeactivate : de.bgReactivate}: ${group.name}`}
        onClick={() => {
          if (group.active && !window.confirm(`${group.name}: ${de.bgDeactivateWarning}`)) return
          send({
            version: view.version,
            kind: 'update',
            group_id: group.id,
            name: group.name,
            active: !group.active,
          })
        }}
      >
        {group.active ? de.bgDeactivate : de.bgReactivate}
      </Button>
    </fieldset>
  )
}

function Membership({ view, user, send }: { view: View; user: View['users'][number]; send: Send }) {
  const [selected, setSelected] = useState(user.group_ids)
  const [preferred, setPreferred] = useState(user.default_id)
  const active = view.groups.filter((group) => group.active)
  const chosen = active.filter((group) => selected.includes(group.id))
  function toggle(id: string, checked: boolean) {
    setSelected(checked ? [...selected, id] : selected.filter((item) => item !== id))
    if (!checked && preferred === id) setPreferred(null)
  }
  return (
    <form
      className="grid min-w-0 gap-3"
      onSubmit={submit(() =>
        send({
          version: view.version,
          kind: 'assign',
          user_id: user.id,
          group_ids: chosen.map((group) => group.id),
          default_id: preferred,
        }),
      )}
    >
      {active.length === 0 ? (
        <p>{de.bgNoActive}</p>
      ) : (
        <fieldset className="grid min-w-0 gap-2 border-0 p-0">
          <legend className="max-w-full break-all font-semibold">
            {de.bgMemberships}: {user.label}
          </legend>
          {active.map((group) => (
            <label key={group.id} className="flex min-h-12 items-center gap-3">
              <input
                type="checkbox"
                className="size-6 shrink-0"
                checked={selected.includes(group.id)}
                onChange={(event) => toggle(group.id, event.target.checked)}
              />
              <span className="min-w-0 break-all">{group.name}</span>
            </label>
          ))}
        </fieldset>
      )}
      <label className="block font-semibold">
        {de.bgDefault}
        <select
          className={field}
          value={preferred ?? ''}
          onChange={(event) => setPreferred(event.target.value || null)}
        >
          <option value="">{de.bgNoDefault}</option>
          {chosen.map((group) => (
            <option key={group.id} value={group.id}>
              {group.name}
            </option>
          ))}
        </select>
      </label>
      <Button type="submit">{de.bgSaveMembers}</Button>
    </form>
  )
}

function Directory() {
  const [user, setUser] = useState('')
  const write = useChange()
  const query = useQuery({
    queryKey: ['session', 'booking-groups'],
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(path, { signal })
      if (!data) throw new Error(de.bgLoadError)
      return data
    },
  })
  const send: Send = (body, onSuccess) => write.mutate(body, { onSuccess })
  if (query.isError)
    return (
      <p role="alert">
        {de.bgLoadError} <Button onClick={() => query.refetch()}>{de.check}</Button>
      </p>
    )
  if (query.isPending) return <p role="status">{de.bgLoading}</p>
  const view = query.data
  const person = view.users.find((item) => item.id === user)
  return (
    <fieldset
      disabled={write.isPending}
      className="grid min-w-0 grid-cols-1 gap-7 border-0 p-0 wrap-anywhere"
    >
      <p>{de.bgExplain}</p>
      <div className="grid gap-2">
        <h3 className="font-bold">{de.bgRequirement}</h3>
        <p>{view.enabled ? de.bgRequired : de.bgOptional}</p>
        <Button
          variant="outline"
          onClick={() => {
            if (view.enabled && !window.confirm(de.bgUnrequireWarning)) return
            send({ version: view.version, kind: 'configure', enabled: !view.enabled })
          }}
        >
          {view.enabled ? de.bgUnrequire : de.bgRequire}
        </Button>
      </div>
      {write.error && (
        <p role="alert" className="text-destructive">
          {write.error instanceof Rejection ? write.error.message : de.bgErrors.failed}
        </p>
      )}
      {write.isSuccess && <p role="status">{de.saved}</p>}
      <h3 className="font-bold">{de.bgGroups}</h3>
      <NameForm
        label={de.bgGroupName}
        action={de.bgCreate}
        initial=""
        send={(name, onSuccess) => send({ version: view.version, kind: 'create', name }, onSuccess)}
      />
      {view.groups.length === 0 && <p>{de.bgNoGroups}</p>}
      {view.groups.map((group) => (
        <GroupRow
          key={`${group.id}:${group.name}:${group.active}`}
          view={view}
          group={group}
          send={send}
        />
      ))}
      <h3 className="font-bold">{de.bgMembers}</h3>
      <Button variant="outline" onClick={() => query.refetch()}>
        {de.bgRefresh}
      </Button>
      {view.users.length === 0 ? (
        <p>{de.bgNoUsers}</p>
      ) : (
        <label className="block font-semibold">
          {de.bgUser}
          <select
            className={field}
            value={person?.id ?? ''}
            onChange={(event) => setUser(event.target.value)}
          >
            <option value="">{de.permChoose}</option>
            {view.users.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {person && (
        <Membership key={`${view.version}:${person.id}`} view={view} user={person} send={send} />
      )}
    </fieldset>
  )
}

export function BookingGroups() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-5">
      <Button aria-expanded={open} onClick={() => setOpen(!open)}>
        {de.bookingGroups}
      </Button>
      {open && <Directory />}
    </div>
  )
}
